#!/usr/bin/env bash
# Server-side helper invoked over SSH by refresh_publisher.sh.
set -euo pipefail
cd ~/masterofbattles/studio
exec 9>publisher-refresh.lock
flock -n 9
src=$1
expected=$2
live=$3
case "$src" in
  ./refresh.??????|./publisher-before.??????) ;;
  *) exit 1 ;;
esac
for file in base/tools/build_web.sh base/project.godot catalog.json release.json initial; do
  test -s "$src/$file"
done
test "$(cat "$src/refresh-pack")" = "$live" || { echo 'Backup is for another deployment.' >&2; exit 1; }
idle() {
  test ! -e data/publish/pending || { echo "Publication in progress" >&2; exit 1; }
  test ! -e publisher/state/deploying || { echo "Unfinished deployment" >&2; exit 1; }
  python3 - <<'PY'
import pathlib, sqlite3
for path in [pathlib.Path('data/studio.db'), *pathlib.Path('data/projects').glob('*/studio.db')]:
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    if db.execute("SELECT 1 FROM jobs WHERE status='Running'").fetchone():
        raise SystemExit('Generation in progress')
PY
}
idle
test "$(docker inspect -f '{{.State.Running}}' mobstudio-studio-1)" = true
test "$(docker inspect -f '{{.State.Running}}' mobpublisher-publisher-1)" = true
trap 'docker start mobpublisher-publisher-1 mobstudio-studio-1 >/dev/null' EXIT
docker stop mobstudio-studio-1
idle
docker stop mobpublisher-publisher-1
idle
echo "$live  ../public/index.pck" | sha256sum -c -
test "$(python3 -c 'import json; print(json.load(open("publisher/state/release.json"))["pack"])')" = "$expected"
backup=$(mktemp -d ./publisher-before.XXXXXX)
echo "Keep this backup path: $backup"
printf '%s\n' "$live" >"$backup/refresh-pack"
cp -a publisher/catalog.json publisher/state/{release.json,initial} "$backup/"
install_copy() {
  local dir=$1
  mv publisher/base "$backup/base"
  if [[ $dir == ./refresh.* ]]; then
    mv "$dir/base" publisher/base
  else
    cp -a "$dir/base" publisher/base
  fi
  cp "$dir/catalog.json" publisher/catalog.json
  cp "$dir/release.json" "$dir/initial" publisher/state/
}
recover() {
  echo "Refresh failed. Restoring $backup." >&2
  docker stop mobpublisher-publisher-1
  if test -d "$backup/base"; then
    if test -d publisher/base; then mv publisher/base "$backup/failed"; fi
    mv "$backup/base" publisher/base
    cp "$backup/catalog.json" publisher/catalog.json
    cp "$backup/release.json" "$backup/initial" publisher/state/
  fi
}
trap 'trap - ERR; recover; exit 1' ERR
set -E
install_copy "$src"
touch "$backup/restart"
docker start mobpublisher-publisher-1
for i in {1..30}; do
  if test data/publish/ready.json -nt "$backup/restart"; then break; fi
  sleep 1
done
test data/publish/ready.json -nt "$backup/restart"
python3 - <<'PY'
import json, pathlib
def read(path):
    return json.loads(pathlib.Path(path).read_text())
ready = read('data/publish/ready.json')
release = read('publisher/state/release.json')
roster = sorted(r[0]+'-'+r[1] for r in read('publisher/catalog.json') if r[0] in ('Creatures','Heroes'))
if ready['roster'] != roster or ready['sprites'] != release['sprites']:
    raise SystemExit('Publisher heartbeat mismatch')
print('Recorded',release['pack'],'with',len(ready['sprites']),'sprites')
PY
docker start mobstudio-studio-1
trap - ERR
trap - EXIT
