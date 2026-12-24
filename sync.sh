#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
host=(ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -i ~/.ssh/gaston bardiel@192.168.1.112)
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
HOME="$dir" "${GODOT:-./godot}" --headless --script tools/art_studio/catalog.gd -- "$dir/catalog.json"
for folder in cities terrain locations ores; do
  mkdir "$dir/$folder"
  cp -r "scripts/world/Tilesets/$folder/." "$dir/$folder/"
done
tar -C "$dir" --exclude=.local --exclude=.config --exclude=.cache --exclude='*.import' --exclude='*.jpg' -czf - . | "${host[@]}" 'cd masterofbattles/studio && mkdir -p catalog && tar xzf - -C catalog'
studio=tools/art_studio
cp "$studio/REVISION" "$dir/REVISION"
if [[ -z $(git -C "$studio" status --porcelain -- .) ]] && git -C "$studio" remote get-url origin | grep -Eq 'github.com[:/]gemascolo/art_studio(\.git)?$'; then
  git -C "$studio" rev-parse HEAD > "$dir/REVISION"
fi
tar -czf - -C "$dir" REVISION -C "$PWD/$studio" app.py Dockerfile requirements.txt compose.yaml static | "${host[@]}" 'cd masterofbattles/studio/src && tar xzf - && docker compose -p mobstudio up -d --build --force-recreate'
