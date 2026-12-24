"""Install a Studio ZIP into an existing Godot project without touching game sources."""
import argparse
import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path


def install(archive, project):
    if not (project/'project.godot').is_file():
        raise ValueError('Expected a Godot project directory')
    root = project.resolve()
    folder = root/'scripts/studio_art'
    if folder.resolve() != folder:
        raise ValueError('Refusing a linked output directory')
    manifest = folder/'manifest.json'
    if manifest.is_symlink():
        raise ValueError('Refusing a linked manifest')
    previous = json.loads(manifest.read_bytes())['assets'] if manifest.exists() else []
    known = {a['path']:a['sha256'] for a in previous}
    changed = 0
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=root) as scratch:
        if z.getinfo('scripts/studio_art/manifest.json').file_size > 4*1024**2:
            raise ValueError('Oversized manifest')
        raw = z.read('scripts/studio_art/manifest.json')
        info = json.loads(raw)
        if info.get('schema') != 1 or not info.get('assets'):
            raise ValueError('Expected an Art Studio v1 export')
        updates = {}
        seen = set()
        for item in info['assets']:
            name = item['path']
            if not re.fullmatch(r'scripts/studio_art/[a-z]+/[A-Za-z0-9_-]+[.]png', name) or name.lower() in seen:
                raise ValueError('Invalid or duplicate asset path')
            seen.add(name.lower())
            dest = root/name
            if dest.resolve() != dest or z.getinfo(name).file_size > 80*1024**2:
                raise ValueError('Unsafe output path or oversized image')
            image = z.read(name)
            if not image.startswith(b'\x89PNG\r\n\x1a\n') or hashlib.sha256(image).hexdigest() != item['sha256']:
                raise ValueError('Damaged PNG or invalid checksum for '+name)
            if dest.exists():
                digest = hashlib.sha256(dest.read_bytes()).hexdigest()
                if digest == item['sha256']:
                    continue
                if digest != known.get(name):
                    raise ValueError('Local edits detected in '+name)
            staged = Path(scratch)/str(len(updates))
            staged.write_bytes(image)
            updates[dest] = staged
        for dest, staged in updates.items():
            dest.parent.mkdir(parents=True,exist_ok=True)
            os.replace(staged,dest)
            changed += 1
        (Path(scratch)/'manifest').write_bytes(raw)
        os.replace(Path(scratch)/'manifest',manifest)
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('project',type=Path)
    args = parser.parse_args()
    print(f'Installed {install(args.archive,args.project)} changed PNGs. Reimport in Godot and rebuild.')
