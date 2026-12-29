#!/usr/bin/env bash
set -euo pipefail
studio=$(cd "$(dirname "$0")" && pwd)
if [[ -f "$studio/../../project.godot" ]]; then
  default_game="$studio/../.."
else
  default_game="$studio/../masterofbattles"
fi
cd "${GAME_DIR:-$default_game}"
host=(ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -i ~/.ssh/gaston bardiel@192.168.1.112)
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
GAME_DIR="$PWD" "$studio/sync_units.sh" "$dir/catalog.json"
for folder in cities terrain locations ores; do
  mkdir "$dir/$folder"
  cp -r "scripts/world/Tilesets/$folder/." "$dir/$folder/"
done
tar -C "$dir" --exclude=.local --exclude=.config --exclude=.cache --exclude='*.import' --exclude='*.jpg' -czf - . | "${host[@]}" 'cd masterofbattles/studio && mkdir -p catalog && tar xzf - -C catalog'
cp "$studio/REVISION" "$dir/REVISION"
if [[ -z $(git -C "$studio" status --porcelain -- .) ]] && git -C "$studio" remote get-url origin | grep -Eq 'github.com[:/]gemascolo/art_studio(\.git)?$'; then
  git -C "$studio" rev-parse HEAD > "$dir/REVISION"
fi
tar -czf - -C "$dir" REVISION -C "$studio" app.py Dockerfile requirements.txt compose.yaml static | "${host[@]}" 'cd masterofbattles/studio/src && tar xzf - && docker compose -p mobstudio up -d --build --force-recreate'
