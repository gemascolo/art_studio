#!/usr/bin/env bash
set -euo pipefail
studio=$(cd "$(dirname "$0")" && pwd)
game=$(cd "${GAME_DIR:-$studio/../masterofbattles}" && pwd)
mode=export
case "${1:-}" in
  --check) mode=check; shift ;;
  --apply) mode=apply; shift ;;
esac
out=${1:-"$studio/godot-catalog.json"}
[[ "$out" = /* ]] || out="$PWD/$out"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
HOME="$tmp" "${GODOT:-$game/godot}" --headless --path "$game" --script "$studio/catalog.gd" -- "$tmp/catalog.json" 2>&1 | tee "$tmp/log"
if grep -Eq 'SCRIPT ERROR|ERROR:' "$tmp/log"; then exit 1; fi
test -s "$tmp/catalog.json"
if [[ "$mode" == export ]]; then
  cp "$tmp/catalog.json" "$out"
  echo "Select $out in Art Studio → Check Godot."
  exit 0
fi
# Authenticate on the studio host. No password or provider keys cross SSH.
ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -i ~/.ssh/gaston bardiel@192.168.1.112 \
  "cd masterofbattles/studio && python3 -c '
import base64, json, pathlib, ssl, sys, urllib.request, urllib.error
ctx=ssl.create_default_context(cafile=\"../tls/server.crt\")
ctx.check_hostname=False
auth=base64.b64encode(b\"admin:\"+pathlib.Path(\"data/password\").read_bytes().strip()).decode()
path=\"/catalog?apply=1\" if sys.argv[1]==\"apply\" else \"/catalog\"
r=urllib.request.Request(\"https://192.168.1.112:8096\"+path,data=sys.stdin.buffer.read(),
    headers={\"Authorization\":\"Basic \"+auth,\"X-Studio\":\"1\",\"Content-Type\":\"application/json\"})
try:
    result=json.load(urllib.request.urlopen(r,context=ctx,timeout=30))
except urllib.error.HTTPError as error:
    sys.exit(json.load(error)[\"error\"])
print(sys.argv[1],json.dumps(result,indent=2,ensure_ascii=False))
' $mode" <"$tmp/catalog.json"
