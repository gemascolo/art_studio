"""Single-purpose Godot publisher. Only the fixed server checkout is executable."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import tempfile
import time
import traceback
import urllib.request

kit, state, queue, live = map(Path, ['/kit','/state','/queue','/live'])
pending = queue/'pending'
files = ('index.pck','index.html')


def digest(stream):
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def checksum(path):
    with path.open('rb') as stream:
        return digest(stream)


def save(path, obj):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj))
    tmp.replace(path)


def status(message, running=True):
    print(message)
    save(queue/'status.json',dict(message=message,running=running,time=time.time()))


def replace_files(source):
    for name in files:
        tmp = live/('.publish-'+name)
        shutil.copyfile(source/name,tmp)
        tmp.chmod(0o644)
        tmp.replace(live/name)


def verify_live(source):
    ctx = ssl.create_default_context(cafile='/server.crt')
    for name in files:
        with urllib.request.urlopen('https://192.168.1.112:8095/'+name,context=ctx,timeout=45) as response:
            if digest(response)!=checksum(source/name):
                raise ValueError('Live verification failed for '+name)


def restore():
    marker = state/'deploying'
    if marker.exists():
        backup = state/marker.read_text()
        replace_files(backup)
        verify_live(backup)
        save(state/'release.json', json.loads((backup/'release.json').read_text()))
        marker.unlink()


def run(command, cwd):
    proc = subprocess.run(command,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          timeout=480,text=True)
    if proc.returncode or 'SCRIPT ERROR:' in proc.stdout or '\nERROR:' in proc.stdout:
        print([line for line in proc.stdout.splitlines() if 'ERROR:' in line][:20],proc.stdout[-500:])
        raise ValueError('Godot failed. Check publisher logs.')
    return proc.stdout


def build(folder, selected):
    status('Importing selected artwork')
    game = folder/'game'
    shutil.copytree(kit/'base',game)
    art = game/'scripts/studio_art'
    for group in ('creatures','heroes'):
        shutil.rmtree(art/group,ignore_errors=True)
        (art/group).mkdir(parents=True)
    for key, expected in selected.items():
        if not re.fullmatch(r'(Creatures|Heroes)-[A-Za-z0-9_-]+',key):
            raise ValueError('Invalid sprite ID')
        group, slug = key.split('-',1)
        src = pending/(key+'.png')
        dest = art/group.lower()/(slug+'.png')
        shutil.copyfile(src,dest)
        if checksum(dest)!=expected:
            raise ValueError('Image checksum mismatch')
    status('Building Godot web game')
    web = folder/'web'
    run(['bash','tools/build_web.sh',str(web)],game)
    status('Testing battle sprites in the exported game')
    log = run(['/kit/godot','--headless','--main-pack',str(web/'index.pck'),
               '--script','/verify_sprites.gd'],game)
    result = next((s[8:] for s in log.splitlines() if s.startswith('SPRITES ')),None)
    if result is None or sorted(json.loads(result))!=sorted(selected):
        raise ValueError('The exported battle sprites do not match the selection.')
    for path in web.iterdir():
        if path.name not in files and checksum(path)!=checksum(live/path.name):
            raise ValueError('Game engine files differ. Refresh the server build kit.')
    return web


def publish(release, roster):
    selected = json.loads((pending/'selection.json').read_text())
    if not selected or not set(selected)<=roster:
        raise ValueError('Selection does not match the installed game roster.')
    if shutil.disk_usage(state).free < 1500*1024**2:
        raise ValueError('Insufficient free space on the server.')
    with tempfile.TemporaryDirectory() as directory:
        web = build(Path(directory),selected)
        if checksum(live/'index.pck')!=release['pack']:
            raise ValueError('Live build changed. Refresh the server build kit.')
        status('Backing up the live game')
        backup = state/time.strftime('backup-%Y%m%d-%H%M%S',time.gmtime())
        backup.mkdir()
        for name in files:
            shutil.copy2(live/name,backup/name)
        save(backup/'release.json',release)
        status('Publishing and verifying the game on port 8095')
        (state/'deploying').write_text(backup.name)
        replace_files(web)
        verify_live(web)
        save(state/'release.json',dict(pack=checksum(web/'index.pck'),sprites=selected))
        (state/'deploying').unlink()
        for old in sorted(state.glob('backup-*'))[:-3]:
            shutil.rmtree(old,ignore_errors=True)
        status(f'Published and verified {len(selected)} sprites. Backup: {backup.name}',False)


def main():
    roster = {r[0]+'-'+r[1] for r in json.loads((kit/'catalog.json').read_text())
              if r[0] in ('Creatures','Heroes')}
    if not (state/'release.json').exists():
        manifest=json.loads((kit/'base/scripts/studio_art/manifest.json').read_text())
        save(state/'release.json',dict(pack=(state/'initial').read_text().strip(),
             sprites={a['id']:a['sha256'] for a in manifest['assets'] if a['id'] in roster}))
    restore()
    while True:
        release = json.loads((state/'release.json').read_text())
        ready = queue/'ready.json'
        if not ready.exists() or time.time()-ready.stat().st_mtime > 10:
            save(ready,dict(roster=sorted(roster),sprites=release['sprites']))
        if pending.exists():
            try:
                publish(release,roster)
            except Exception as exc:
                traceback.print_exc()
                restore()
                status('Publication failed. Previous game retained. '+str(exc)[:200],False)
            current = json.loads((state/'release.json').read_text())
            save(ready,dict(roster=sorted(roster),sprites=current['sprites']))
            shutil.rmtree(pending)
        time.sleep(2)


if __name__=='__main__':
    main()
