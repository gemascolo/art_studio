#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mode=${1:---check}
case "$mode" in
  --check|--apply) ;;
  --undo) [[ ${2:-} =~ ^\./publisher-before\.[[:alnum:]]{6}$ ]] || { echo 'Provide the backup path printed during installation.' >&2; exit 2; } ;;
  *) echo 'Usage: ./refresh_publisher.sh [--check | --apply | --undo ./publisher-before.XXXXXX]' >&2; exit 2 ;;
esac
GAME=$(realpath "${GAME_DIR:-../masterofbattles}")
host=(ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -i ~/.ssh/gaston bardiel@192.168.1.112)
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
trap 'tail -n 12 "$WORK"/*.log 2>/dev/null || true' ERR
"${host[@]}" 'cd ~/masterofbattles/studio && cat publisher/state/release.json' >"$WORK/previous.json"
OLD=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["pack"])' "$WORK/previous.json")
[[ $OLD =~ ^[0-9a-f]{64}$ ]] || exit 2
actual=$("${host[@]}" 'sha256sum ~/masterofbattles/public/index.pck' | cut -d' ' -f1)
echo "Live pack: $actual"
echo "Publisher: $OLD"
[[ $actual =~ ^[0-9a-f]{64}$ ]] || exit 1
if [[ $mode == --undo ]]; then
  [[ $actual == "$OLD" ]] || { echo 'Live pack changed. Refusing rollback.' >&2; exit 1; }
  "${host[@]}" bash -s -- "$2" "$actual" "$actual" <replace_publisher.sh
  exit
fi
if [[ $actual == "$OLD" ]]; then
  echo "Live and publisher packs agree. No refresh required."
  exit 0
fi
LIVE=$actual
cat >"$WORK/version.gd" <<'GD'
extends SceneTree
func _initialize():
    print("VERSION ",load("res://scripts/ui/game_version.gd").text())
    quit()
GD
probe=$(cat <<'REMOTE'
docker exec -i mobpublisher-publisher-1 sh -ec '
  file=$(mktemp --suffix=.gd)
  cat > "$file"
  timeout 30 /kit/godot --headless --main-pack /live/index.pck --script "$file"
  rm -f "$file"
'
REMOTE
)
"${host[@]}" "$probe" <"$WORK/version.gd" >"$WORK/version.log" 2>&1
short=$(sed -nE 's/^VERSION .* · ([0-9a-f]{7,40}) · [0-9-]+$/\1/p' "$WORK/version.log")
[[ $short =~ ^[0-9a-f]{7,40}$ ]] || { echo "Cannot identify live game commit." >&2; exit 1; }
COMMIT=$(git -C "$GAME" rev-parse --verify --end-of-options "$short^{commit}")
echo "Checking game commit $COMMIT"

KIT="$WORK/kit"
mkdir -p "$KIT/base/tools"
git -C "$GAME" archive "$COMMIT" scripts scenes project.godot | tar xf - -C "$KIT/base"
if git -C "$GAME" cat-file -e "$COMMIT:tools/build_web.sh" 2>/dev/null; then
  git -C "$GAME" show "$COMMIT:tools/build_web.sh" >"$KIT/base/tools/build_web.sh"
else
  cp "$GAME/tools/build_web.sh" "$KIT/base/tools/"
fi
echo "7f60c3d67c828980a613cc168efd98fb494e0c9e13ac6c5bea7615f38d1cb491  $KIT/base/tools/build_web.sh" | sha256sum -c -
cp -a "$KIT/base" "$WORK/check"
HOME="$WORK" "$GAME/godot" --headless --path "$WORK/check" --import >"$WORK/import.log" 2>&1
HOME="$WORK" "$GAME/godot" --headless --path "$WORK/check" --script "$PWD/catalog.gd" -- "$KIT/catalog.json" >"$WORK/catalog.log" 2>&1
if grep 'ERROR:' "$WORK/import.log" "$WORK/catalog.log"; then exit 1; fi
test -s "$KIT/catalog.json"
GODOT="$GAME/godot" bash "$KIT/base/tools/build_web.sh" "$WORK/web" >"$WORK/build.log" 2>&1
if grep 'ERROR:' "$WORK/build.log"; then exit 1; fi
HOME="$WORK" timeout 60 "$GAME/godot" --headless --main-pack "$WORK/web/index.pck" --script "$PWD/verify_sprites.gd" >"$WORK/candidate.log" 2>&1
HOME="$WORK" timeout 30 "$GAME/godot" --headless --main-pack "$WORK/web/index.pck" --script "$WORK/version.gd" >"$WORK/built-version.log" 2>&1
diff <(grep '^VERSION ' "$WORK/version.log") <(grep '^VERSION ' "$WORK/built-version.log")
"${host[@]}" 'docker exec mobpublisher-publisher-1 timeout 60 /kit/godot --headless --main-pack /live/index.pck --script /verify_sprites.gd' >"$WORK/live.log" 2>&1
"${host[@]}" 'cd ~/masterofbattles && sha256sum public/index.pck public/index.wasm public/index.js public/index.png public/index.audio*.js' >"$WORK/live.sha256"
python3 - "$WORK" "$OLD" "$LIVE" <<'PY'
import collections, hashlib, json, pathlib, sys
work = pathlib.Path(sys.argv[1])
kit = work/'kit'
release = json.loads((work/'previous.json').read_text())
def require(ok, message):
    if not ok:
        raise SystemExit(message)
require(release['pack'] == sys.argv[2], 'Publisher state changed. Stop and investigate.')
for line in (work/'live.sha256').read_text().splitlines():
    digest, path = line.split()
    name = pathlib.Path(path).name
    expected = sys.argv[3] if name == 'index.pck' else hashlib.sha256((work/'web'/name).read_bytes()).hexdigest()
    require(digest == expected, 'Unexpected live file: '+name)
catalog = json.loads((kit/'catalog.json').read_text())
counts = collections.Counter(r[0] for r in catalog)
require(set(counts)=={'Creatures','Heroes','Buildings'}, 'Incomplete catalog')
roster = {r[0]+'-'+r[1] for r in catalog if r[0] in ('Creatures','Heroes')}
require(len(roster)==counts['Creatures']+counts['Heroes'], 'Duplicate game ID')
art = kit/'base/scripts/studio_art'
sprites = {group+'-'+p.stem:hashlib.sha256(p.read_bytes()).hexdigest()
           for group in ('Creatures','Heroes') for p in (art/group.lower()).glob('*.png')}
require(sprites and sprites==release['sprites'] and sprites.keys()<=roster, 'Sprite checksum or roster mismatch')
manifest = json.loads((art/'manifest.json').read_text())
require({a['id']:a['sha256'] for a in manifest['assets'] if a['id'] in roster} == sprites, 'Bootstrap manifest mismatch')
for name in ('candidate','live'):
    log = (work/(name+'.log')).read_text()
    loaded = [json.loads(s[8:]) for s in log.splitlines() if s.startswith('SPRITES ')]
    require('ERROR:' not in log and len(loaded)==1 and sorted(loaded[0])==sorted(sprites), name+' battle test failed')
release['pack'] = sys.argv[3]
(kit/'release.json').write_text(json.dumps(release))
print('Validated',dict(counts),'and',len(sprites),'battle sprites.')
PY
if [[ $OLD == "$LIVE" ]]; then
  echo 'Publisher already synchronized.'
  exit 0
fi
if [[ $mode == --check ]]; then
  echo 'Refresh needed. Run with --apply to install.'
  exit 0
fi

printf '%s\n' "$LIVE" >"$KIT/initial"
printf '%s\n' "$LIVE" >"$KIT/refresh-pack"
STAGE=$("${host[@]}" 'cd ~/masterofbattles/studio && mktemp -d ./refresh.XXXXXX')
[[ $STAGE =~ ^\./refresh\.[[:alnum:]]{6}$ ]]
tar -C "$KIT" -czf - base catalog.json initial release.json refresh-pack |
  "${host[@]}" "cd ~/masterofbattles/studio && tar xzf - -C $STAGE"
"${host[@]}" bash -s -- "$STAGE" "$OLD" "$LIVE" <replace_publisher.sh
