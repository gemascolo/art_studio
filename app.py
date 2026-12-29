import base64
import hashlib
import hmac
import io
import json
import math
import time
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path


import requests
from flask import Flask, abort, g, has_request_context, jsonify, request, send_file
from PIL import Image, ImageOps
from werkzeug.exceptions import HTTPException

app = Flask(__name__)
revision = Path(__file__).with_name('REVISION').read_text().strip()
if not re.fullmatch(r'[0-9a-f]{40}', revision):
    revision = None
app.config['MAX_CONTENT_LENGTH'] = 13 * 1024**2
data = Path(os.getenv('STUDIO_DATA', '/data'))
source = Path(os.getenv('STUDIO_SOURCE', '/catalog'))
password = (data/'password').read_text().strip()
assert password
alternate = os.getenv('STUDIO_IMAGE_ENDPOINT','').rstrip('/')
alternate_model = os.getenv('STUDIO_IMAGE_MODEL','')
pool = ThreadPoolExecutor(max_workers=1)
models = ['gpt-image-2.6-flare', 'gpt-image-2.6-sunburst']
google_model = 'gemini-3.1-flash-image'
google_models = {
    google_model: 'Nano Banana 2 (Gemini 3.1 Flash Image)',
    'gemini-nano-banana-3': 'Nano Banana 3',
    'gemini-nano-banana-2.1': 'Nano Banana 2.1',
    'gemini-3.1-flash-lite-image': 'Nano Banana 2 Lite',
    'gemini-3-pro-image': 'Nano Banana Pro',
    'gemini-2.5-flash-image': 'Nano Banana (Gemini 2.5)',
}
google_url = 'https://generativelanguage.googleapis.com/v1beta/models'
models.extend(google_models)
providers = {'openai','google'}
if alternate:
    providers.add('alternate')
    if not alternate.startswith('https://') or not alternate_model or alternate_model in models:
        raise ValueError('Provide a separate HTTPS Images API and distinct model name')
    models.append(alternate_model)


@contextmanager
def db(folder=None):
    if folder is None:
        folder = g.folder if has_request_context() else data
    con = sqlite3.connect(folder/'studio.db', timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def png(image):
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def pixels(raw):
    try:
        with Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as image:
            if image.width * image.height > 16000000 or getattr(image, 'is_animated', False):
                raise ValueError()
            clean = ImageOps.exif_transpose(image).convert('RGBA')
            clean.info.clear()
            return clean
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        abort(400, 'Use a still PNG, JPEG or WebP up to 16 megapixels.')


def store(con, asset, image, kind, job=None):
    raw = png(image)
    digest = hashlib.sha256(raw).hexdigest()
    if kind == 'Game' and con.execute(
            "SELECT 1 FROM versions WHERE asset=? AND kind='Game' AND digest=?", (asset,digest)).fetchone():
        return
    thumb = image.copy()
    thumb.thumbnail((320,320))
    return con.execute('''INSERT INTO versions(asset,kind,digest,w,h,raw,thumb,job)
        VALUES(?,?,?,?,?,?,?,?)''', (asset,kind,digest,*image.size,raw,png(thumb),job)).lastrowid


def catalog():
    for race in sorted((source/'cities').iterdir()):
        if race.is_dir():
            label = race.name.replace('_',' ').title()
            for tier in ['outpost','town','city','metropolis']:
                file = race/(tier+'.png')
                yield ['Cities',race.name+'_'+tier,label+' '+tier.title(),label,tier], pixels(file.read_bytes()) if file.exists() else None
    for folder,kind in [('terrain','Terrain'),('ores','Resources'),('locations','Locations')]:
        for file in sorted((source/folder).glob('*.png')):
            im = pixels(file.read_bytes())
            name = file.stem.replace('_',' ').title()
            if folder == 'terrain':
                for i in range(im.width//im.height):
                    yield [kind,f'{file.stem}_{i+1}',f'{name} {i+1}', '',name], im.crop((i*im.height,0,(i+1)*im.height,im.height))
            else:
                yield [kind,file.stem,name,'',''], im


groups = ['Creatures','Heroes','Buildings','Cities','Terrain','Resources','Locations']
managed = groups[:3]


def record(con, asset, action, details=''):
    con.execute('INSERT INTO changes(asset,action,details) VALUES(?,?,?)',(asset,action,details))


def reconcile(con, snapshot):
    """Apply one complete game snapshot inside the caller's transaction."""
    existing = {r['id']:r for r in con.execute('SELECT * FROM assets')}
    seen = set()
    changes = []
    if not isinstance(snapshot,list):
        abort(400,'Expected a Godot catalog array.')
    for entry in snapshot:
        if (not isinstance(entry,list) or len(entry) not in (5,6)
                or not all(isinstance(x,str) for x in entry[:5])
                or entry[0] not in managed or not re.fullmatch('[A-Za-z0-9_-]+',entry[1])
                or not entry[2].strip() or (len(entry)==6 and not isinstance(entry[5],dict))):
            abort(400,'Invalid Godot catalog entry.')
        category,slug,name,race,tag = entry[:5]
        key = category+'-'+slug
        if key in seen:
            abort(400,'Duplicate ID '+key)
        seen.add(key)
        old = existing.get(key)
        if old and old['origin']=='Studio':
            abort(409,'Studio resource already uses '+key+'. Resolve the ID conflict before syncing.')
        previous = json.loads(old['definition']) if old and old['definition'] else {}
        definition = dict(name=name,race=race,tag=tag)
        if len(entry)==6:
            definition['stats'] = entry[5]
        elif 'stats' in previous:
            definition['stats'] = previous['stats']
        saved = json.dumps(definition,sort_keys=True)
        if not old:
            con.execute('INSERT INTO assets(id,category,name,race,tag,definition) VALUES(?,?,?,?,?,?)',
                        (key,category,name,race,tag,saved))
            changes.append((key,'Added by Godot',name))
            continue
        baseline = previous or {k:old[k] for k in ('name','race','tag')}
        fields = [k for k in ('name','race','tag') if baseline[k]!=definition[k]]
        before,after = baseline.get('stats',{}),definition.get('stats',{})
        stats = sorted(k for k in before.keys()|after.keys() if before.get(k)!=after.get(k)) if before else []
        if old['absent']:
            changes.append((key,'Returned to Godot',name))
        if fields or stats:
            diff = {k:[baseline[k],definition[k]] for k in fields}
            diff.update({k:[before.get(k),after.get(k)] for k in stats})
            changes.append((key,'Modified by Godot',json.dumps(diff,ensure_ascii=False)))
        # Preserve local labels when the corresponding game field did not change.
        values = [definition[k] if k in fields else old[k] for k in ('name','race','tag')]
        if saved!=old['definition'] or old['absent']:
            con.execute("""UPDATE assets SET name=?,race=?,tag=?,definition=?,absent=0,
                archived=CASE WHEN archived='Godot' THEN '' ELSE archived END WHERE id=?""",
                (*values,saved,key))
    for key,old in existing.items():
        if old['category'] not in managed or old['origin']=='Studio' or old['absent'] or key in seen:
            continue
        if con.execute("SELECT 1 FROM jobs WHERE asset=? AND status='Running'",(key,)).fetchone():
            abort(409,'Wait for the running generation before removing '+key)
        con.execute("""UPDATE assets SET absent=1,archived=CASE WHEN archived='' THEN 'Godot'
                       ELSE archived END WHERE id=?""",(key,))
        changes.append((key,'Removed from Godot',old['name']))
    for item in changes:
        record(con,*item)
    return changes


@app.post('/catalog')
def sync_catalog():
    if g.project['id'] != default_id:
        abort(409,'This catalog belongs to Master of Battles.')
    snapshot = request.get_json()
    if not isinstance(snapshot,list) or any(not any(isinstance(r,list) and r and r[0]==g for r in snapshot) for g in managed):
        abort(400,'Incomplete catalog. Include creatures, heroes and buildings.')
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        changes = reconcile(con,snapshot)
        counts = dict(con.execute("SELECT category,count(*) FROM assets WHERE archived='' GROUP BY category"))
        if request.args.get('apply')!='1':
            con.rollback()
        return jsonify(changes=changes,counts=counts)


@app.get('/changes')
def changes():
    with db() as con:
        return jsonify(rows(con,'SELECT * FROM changes ORDER BY id DESC'))


@app.post('/resources')
def resources():
    f = request.form
    op = f['op']
    with db() as con:
        con.execute('BEGIN IMMEDIATE')
        if op in ('create','update'):
            name,race,tag = (f.get(k,'').strip() for k in ('name','race','tag'))
            if not name or max(map(len,(name,race,tag)))>120:
                abort(400,'Provide a name and keep each field within 120 characters.')
        if op=='create':
            group,slug = f['category'],f['slug'].strip()
            if group not in g.project["groups"] or not re.fullmatch('[a-z0-9_-]{1,96}',slug):
                abort(400,'Choose a category and a lowercase ID using letters, numbers, hyphens or underscores.')
            key = group+'-'+slug
            if con.execute('SELECT 1 FROM assets WHERE id=? COLLATE NOCASE',(key,)).fetchone():
                abort(409,'ID already exists. Check deleted resources as well.')
            con.execute("INSERT INTO assets(id,category,name,race,tag,origin) VALUES(?,?,?,?,?,'Studio')",
                        (key,group,name,race,tag))
            record(con,key,'Created',name)
        else:
            key = f['id']
            old = con.execute('SELECT * FROM assets WHERE id=?',(key,)).fetchone()
            if not old:
                abort(404)
            if bool(old['archived']) != (op=='restore'):
                abort(409,'Resource state changed. Refresh the library.')
            if op=='update':
                con.execute('UPDATE assets SET name=?,race=?,tag=? WHERE id=?',(name,race,tag,key))
                record(con,key,'Edited',json.dumps({k:[old[k],v] for k,v in
                       [('name',name),('race',race),('tag',tag)] if old[k]!=v},ensure_ascii=False))
            elif op in ('delete','restore'):
                if con.execute("SELECT 1 FROM jobs WHERE asset=? AND status='Running'",(key,)).fetchone():
                    abort(409,'Wait for the running generation to finish.')
                con.execute('UPDATE assets SET archived=? WHERE id=?',('Studio' if op=='delete' else '',key))
                record(con,key,'Deleted' if op=='delete' else 'Restored',old['name'])
            else:
                abort(400)
        return jsonify(id=key)


def setup(folder=None):
    with db(folder or data) as con:
        con.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, category,name,race,tag,current INTEGER,prompt TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY,asset,kind,digest,w,h,raw BLOB,thumb BLOB,job,created DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,asset,params,ref,status,cost REAL,usage,created DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY,asset,action,details,created DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        UPDATE jobs SET status='Interrupted. Check billing before retrying.' WHERE status='Running';
        ''')
        columns = {r['name'] for r in con.execute('PRAGMA table_info(assets)')}
        for col,default in [('archived',"''"),('origin',"'Godot'"),('definition',"''"),('absent','0')]:
            if col not in columns:
                con.execute(f'ALTER TABLE assets ADD COLUMN {col} DEFAULT {default}')
        if folder is not None:
            return
        raw = (source/'catalog.json').read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if not con.execute("SELECT 1 FROM settings WHERE key='catalog' AND value=?",(digest,)).fetchone():
            snapshot = json.loads(raw)
            if not snapshot or any(not any(row[0]==g for row in snapshot) for g, in con.execute(
                    "SELECT DISTINCT category FROM assets WHERE origin='Godot' AND category IN ('Creatures','Heroes','Buildings')")):
                raise ValueError('Incomplete game catalog')
            reconcile(con,snapshot)
            con.execute("INSERT OR REPLACE INTO settings VALUES('catalog',?)",(digest,))
        for row, image in catalog():
            category, slug, name, race, tag = row
            asset = category+'-'+slug
            con.execute('''INSERT INTO assets(id,category,name,race,tag) VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO NOTHING''',
                (asset,category,name,race,tag))
            if image:
                version = store(con,asset,image,'Game')
                if version:
                    con.execute("""UPDATE assets SET current=? WHERE id=? AND
                      (current IS NULL OR current IN (SELECT id FROM versions WHERE kind='Game'))""",(version,asset))


default_id = 'master-of-battles'


def projects():
    entries = {default_id:dict(id=default_id,name='Master of Battles',groups=groups,style='')}
    for file in sorted((data/'projects').glob('*/project.json')):
        entries[file.parent.name] = json.loads(file.read_text())
    return entries


setup()
for project_id in projects():
    if project_id != default_id:
        setup(data/'projects'/project_id)


@app.post('/projects')
def create_project():
    name = request.form.get('name','').strip()
    slug = request.form.get('slug','').strip()
    style = request.form.get('style','').strip()
    categories = [x.strip() for x in request.form.get('categories','').split(',')]
    if not name or len(name)>80 or len(style)>1000 or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}',slug):
        abort(400,'Provide a project name and a valid lowercase project ID.')
    if len(categories)>30 or any(not re.fullmatch('[A-Za-z]{1,32}',x) for x in categories) or len(set(x.lower() for x in categories))!=len(categories):
        abort(400,'Use up to 30 unique category names with letters only, separated by commas.')
    if slug in projects():
        abort(409,'Project ID already exists.')
    folder = data/'projects'/slug
    try:
        folder.mkdir(mode=0o700,parents=True)
    except FileExistsError:
        abort(409,'Project ID already exists.')
    setup(folder)
    project = dict(id=slug,name=name,style=style,groups=categories)
    tmp = folder/'project.tmp'
    tmp.write_text(json.dumps(project))
    tmp.replace(folder/'project.json')
    return jsonify(project),201


@app.before_request
def auth():
    user = request.authorization
    if not user or user.type != 'basic' or user.username != 'admin' or not hmac.compare_digest(
            (user.password or '').encode(), password.encode()):
        return 'Sign in to Art Studio',401,{'WWW-Authenticate':'Basic realm="Art Studio"'}
    if request.method == 'POST' and request.headers.get('X-Studio') != '1':
        abort(403)
    if request.endpoint == 'static':
        return
    slug = request.args.get('project',default_id)
    g.projects = projects()
    if slug not in g.projects:
        abort(404,'Unknown project.')
    g.project = g.projects[slug]
    g.folder = data if slug==default_id else data/'projects'/slug


@app.after_request
def headers(response):
    response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response


@app.errorhandler(HTTPException)
def error(exc):
    return jsonify(error=exc.description),exc.code


@app.get('/')
def index():
    return app.send_static_file('index.html')


def rows(con,sql,args=()):
    return [dict(row) for row in con.execute(sql,args)]


@app.get('/api')
def overview():
    with db() as con:
        assets = rows(con,'''SELECT a.id,a.category,a.name,a.race,a.tag,a.current,a.prompt,a.origin,a.archived,a.absent,coalesce(v.kind,'Missing') status,
            (SELECT count(*) FROM versions WHERE asset=a.id AND kind!='Reference') total
            FROM assets a LEFT JOIN versions v ON v.id=a.current ORDER BY a.rowid''')
        jobs = rows(con,'SELECT * FROM jobs ORDER BY id DESC')
        library = rows(con,'''SELECT v.id,v.asset,v.kind FROM versions v
            JOIN assets a ON a.id=v.asset ORDER BY a.name, v.id DESC''')
        return jsonify(revision=revision,groups=g.project['groups'],project=g.project,
                       projects={k:v['name'] for k,v in g.projects.items()},
                       assets=assets,library=library,jobs=jobs,key=(g.folder/'openai').exists(),models=models,
                       googleModels=google_models,serverTime=time.time(),googleKey=(g.folder/'google').exists(),
                       alternate=alternate,alternateKey=(g.folder/'alternate').exists(),alternateModel=alternate_model)


@app.route('/publish',methods=['GET','POST'])
def publication():
    if g.project['id'] != default_id:
        abort(403,'Publishing is only configured for Master of Battles.')
    queue = data/'publish'
    ready = queue/'ready.json'
    pending = queue/'pending'
    status_file = queue/'status.json'
    if not ready.is_file():
        abort(503,'The game publisher is not configured.')
    running = pending.exists()
    if not running and time.time()-ready.stat().st_mtime>30:
        abort(503,'The game publisher is offline.')
    server = json.loads(ready.read_text())
    status = json.loads(status_file.read_text()) if status_file.exists() else {}
    if running and not status.get('running'):
        status = dict(message='Queued for publication')
    if running and request.method=='POST':
        abort(409,'A publication is already running.')
    with db() as con:
        con.execute('BEGIN')
        choices = rows(con,"""SELECT a.id,a.name,v.digest,v.id AS version FROM assets a
            JOIN versions v ON a.current=v.id AND a.id=v.asset
            WHERE a.archived='' AND a.category IN ('Creatures','Heroes')
            AND v.kind IN ('Generated','Upload') ORDER BY a.id""")
        selected = {a['id']:a['digest'] for a in choices if a['id'] in server['roster']}
        previous = server['sprites']
        changed = [a for a in choices if a['id'] in selected and previous.get(a['id'])!=a['digest']]
        removed = sorted(previous.keys()-selected.keys())
        excluded = [a['name'] for a in choices if a['id'] not in selected]
        token = hashlib.sha256(json.dumps([previous,selected],sort_keys=True).encode()).hexdigest()
        if request.method=='GET':
            return jsonify(total=len(selected),changed=changed,removed=removed,excluded=excluded,
                           token=token,running=running,status=status)
        if request.form.get('token')!=token:
            abort(409,'Selection changed. Reopen Publish to Game to review it.')
        if not selected or not (changed or removed):
            abort(409,'No eligible changes to publish.')
        # Only a completely written snapshot becomes visible to the worker.
        with tempfile.TemporaryDirectory(dir=queue,ignore_cleanup_errors=True) as temp:
            staging = Path(temp)
            for a in choices:
                if a['id'] in selected:
                    raw = con.execute('SELECT raw FROM versions WHERE id=?',(a['version'],)).fetchone()[0]
                    (staging/(a['id']+'.png')).write_bytes(raw)
            (staging/'selection.json').write_text(json.dumps(selected))
            try:
                staging.rename(pending)
            except OSError:
                if pending.exists():
                    abort(409,'A publication is already running.')
                raise
        return jsonify(queued=True),202


def export_manifest(con):
    entries = []
    for row in con.execute("""
        SELECT a.id,a.category,v.id AS version,v.kind,v.digest,v.w,v.h,
               json_extract(j.params,'$.model') AS model
        FROM assets a JOIN versions v ON v.id=a.current AND v.asset=a.id
        LEFT JOIN jobs j ON j.id=v.job
        WHERE a.archived='' AND v.kind IN ('Upload','Generated') ORDER BY a.id
    """):
        category = row['category']
        slug = row['id'].removeprefix(category+'-')
        if not re.fullmatch('[A-Za-z]+',category) or not re.fullmatch('[A-Za-z0-9_-]+',slug):
            abort(409, 'Invalid asset ID in selection.')
        path = f'scripts/studio_art/{category.lower()}/{slug}.png'
        entries.append(dict(id=row['id'], version=row['version'], kind=row['kind'],
                            model=row['model'], width=row['w'], height=row['h'],
                            sha256=row['digest'], path=path))
    if not entries:
        abort(409, 'Set a generated or uploaded version as current first.')
    return dict(schema=1, project=g.project['id'], revision=revision,
                exported=datetime.now(timezone.utc).isoformat(),assets=entries)


@app.get('/export.json')
def download_manifest():
    with db() as con:
        return jsonify(export_manifest(con))


@app.get('/export.zip')
def export_game():
    archive = tempfile.SpooledTemporaryFile(max_size=4 * 1024**2)
    try:
        with db() as con, zipfile.ZipFile(archive, 'w') as bundle:
            con.execute('BEGIN')
            manifest = export_manifest(con)
            for item in manifest['assets']:
                raw = con.execute('SELECT raw FROM versions WHERE id=?',(item['version'],)).fetchone()[0]
                if hashlib.sha256(raw).hexdigest() != item['sha256']:
                    abort(409, 'Image checksum mismatch for '+item['id'])
                bundle.writestr(item['path'],raw)
            bundle.writestr('scripts/studio_art/manifest.json', json.dumps(manifest,indent=2))
        archive.seek(0)
        return send_file(archive, mimetype='application/zip', as_attachment=True,
                         download_name=g.project['id']+'-art.zip', conditional=False)
    except Exception:
        archive.close()
        raise


@app.get('/image/<int:version>')
def image(version):
    with db() as con:
        field = 'thumb' if 'small' in request.args else 'raw'
        row = con.execute(f'SELECT {field} FROM versions WHERE id=?',(version,)).fetchone()
        if not row:
            abort(404)
        return row[0],200,{'Content-Type':'image/png'}


@app.post('/key')
def key():
    value = request.form.get('key','').strip()
    provider = request.form.get('provider','openai')
    if provider not in providers:
        abort(400,'Unknown provider')
    path = g.folder/provider
    if not value:
        path.unlink(missing_ok=True)
    else:
        if not value.isascii() or not value.isprintable() or len(value)>512:
            abort(400,'Invalid key')
        temp = path.with_suffix('.new')
        temp.touch(mode=0o600)
        temp.write_text(value)
        temp.replace(path)
    return jsonify(ok=True)


@app.route('/asset/<asset>',methods=['GET','POST'])
def detail(asset):
    with db() as con:
        if not con.execute('SELECT 1 FROM assets WHERE id=?',(asset,)).fetchone():
            abort(404)
        if request.method == 'POST':
            con.execute('BEGIN IMMEDIATE')
            if con.execute("SELECT 1 FROM assets WHERE id=? AND archived!=''",(asset,)).fetchone():
                abort(409,'Restore this resource before editing.')
            change(con,asset)
        return jsonify(rows(con,'''SELECT id,kind,w,h,job,created FROM versions
            WHERE asset=? ORDER BY id DESC''',(asset,)))


def change(con,asset):
    f = request.form
    op = f['op']
    if op in ('upload','reference'):
        v = store(con,asset,pixels(request.files['file'].read()),'Upload' if op=='upload' else 'Reference')
        if op == 'upload':
            con.execute('UPDATE assets SET current=? WHERE id=?',(v,asset))
        return
    if op == 'select':
        if not con.execute("SELECT 1 FROM versions WHERE id=? AND asset=? AND kind!='Reference'",(f['v'],asset)).fetchone():
            abort(400)
        con.execute('UPDATE assets SET current=? WHERE id=?',(f['v'],asset))
        return
    prompt = f['prompt'].strip()
    if not prompt or len(prompt)>8000:
        abort(400,'Enter a prompt of up to 8,000 characters.')
    con.execute('UPDATE assets SET prompt=? WHERE id=?',(prompt,asset))
    if op == 'save':
        return
    if op != 'generate':
        abort(400)
    google = f['model'] in google_models
    provider = 'google' if google else 'alternate' if alternate and f['model']==alternate_model else 'openai'
    if not (g.folder/provider).exists():
        abort(409,'Add a provider key in Settings.')
    options = dict(model=models, quality=['low','medium','high'],background=['transparent','opaque'],
                   size=['1024x1024','1536x1024','1024x1536'],n=['1','2','3','4'])
    if google:
        options.update(quality=['auto'],n=['1'])
        if f['model'] != 'gemini-nano-banana-3':
            options['background'] = ['opaque']
    if any(f[k] not in choices for k,choices in options.items()):
        abort(400)
    params = {k:f[k] for k in options}
    params.update(prompt=prompt,n=int(f['n']),output_format='png')
    ref = f.get('ref') or None
    if ref and not con.execute('SELECT 1 FROM versions WHERE id=?',(ref,)).fetchone():
        abort(400,'Reference image not found.')
    if con.execute("SELECT 1 FROM jobs WHERE status='Running'").fetchone():
        abort(409,'Wait for the current generation to finish.')
    job = con.execute("INSERT INTO jobs(asset,params,ref,status) VALUES(?,?,?,'Running')",
                      (asset,json.dumps(params),ref)).lastrowid
    con.commit()
    pool.submit(generate,job,asset,params,ref,g.folder)


def estimate(usage):
    parts = usage.get('input_tokens_details') or {}
    if 'output_tokens' not in usage or 'text_tokens' not in parts:
        return None
    return (parts['text_tokens']*5 + parts.get('image_tokens',0)*8 + usage['output_tokens']*30)/1e6


def google_error(response, secret):
    status = f'Google HTTP {response.status_code}'
    info = {}
    try:
        error = response.json().get('error', {})
        details = error.get('details') or []
        messages = [error.get('status'), error.get('message')]
        for detail in details:
            messages.append(detail.get('reason'))
            for violation in detail.get('violations', []):
                messages.extend(violation.get(k) for k in ('quotaId','quotaMetric','quotaValue'))
        status += ' · ' + ' · '.join(str(m) for m in messages if m is not None)
    except (ValueError, AttributeError, TypeError):
        details = []
    delays = [response.headers.get('Retry-After')]
    delays.extend(d.get('retryDelay') for d in details if isinstance(d, dict))
    for delay in delays:
        try:
            seconds = math.ceil(float(str(delay).removesuffix('s')))
            if 0 < seconds <= 604800:
                info['retryAt'] = time.time() + seconds
                break
        except (ValueError, OverflowError):
            continue
    return status.replace(secret, '[redacted]')[:1200], info


@app.post('/key/google/test')
def test_google_key():
    if not (g.folder/'google').exists():
        abort(409, 'Save a Google key first.')
    secret = (g.folder/'google').read_text()
    try:
        response = requests.get(google_url, params={'pageSize':1000},
                                headers={'x-goog-api-key':secret}, timeout=(5,15), allow_redirects=False)
        if response.status_code != 200:
            abort(502, google_error(response, secret)[0])
        available = [m['name'].removeprefix('models/') for m in response.json()['models']
                     if 'generateContent' in m.get('supportedGenerationMethods', [])]
        return jsonify(models=[label for model,label in google_models.items() if model in available])
    except (requests.RequestException, ValueError, KeyError):
        abort(502, 'Unable to read the Google model list.')


def generate(job,asset,params,ref,folder):
    usage = {}
    result = None
    stage = 'preparing request'
    status = 'Failed to process result. Check provider usage before retrying.'
    try:
        google = params['model'] in google_models
        custom = alternate and params['model']==alternate_model
        raw = None
        if ref:
            with db(folder) as con:
                raw = con.execute('SELECT raw FROM versions WHERE id=?',(ref,)).fetchone()[0]
        if google:
            headers = {'x-goog-api-key': (folder/'google').read_text()}
            url = f"{google_url}/{params['model']}:generateContent"
            parts = [{'text': params['prompt']}]
            if raw:
                parts.append({'inlineData': {'mimeType': 'image/png',
                                              'data': base64.b64encode(raw).decode('ascii')}})
            ratio = {'1024x1024':'1:1','1536x1024':'3:2','1024x1536':'2:3'}[params['size']]
            args = dict(json={'contents': [{'parts': parts}], 'generationConfig': {
                'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': ratio, 'imageSize': '1K'}}})
            if params['model'] == 'gemini-nano-banana-3':
                args['json']['generationConfig']['imageConfig']['background'] = params['background'].upper()
            if params['model'] == 'gemini-2.5-flash-image':
                del args['json']['generationConfig']['imageConfig']['imageSize']
        else:
            secret = folder/('alternate' if custom else 'openai')
            headers = {'Authorization':'Bearer '+secret.read_text()}
            url = (alternate if custom else 'https://api.openai.com/v1')+'/images/'
            if raw:
                args = dict(data=params,files={'image':('reference.png',raw,'image/png')})
                url += 'edits'
            else:
                args = dict(json=params)
                url += 'generations'
        response = requests.post(url,headers=headers,timeout=(10,300),allow_redirects=False,**args)
        if response.status_code != 200:
            if google:
                status, usage = google_error(response, headers['x-goog-api-key'])
                return
            status = {401:'Invalid key',403:'Model access denied',429:'Check quota or rate limit',
                      400:'Provider rejected inputs. Check prompt, model and settings.'}.get(
                          response.status_code, f'Provider error {response.status_code}')
            return
        stage = 'reading provider response'
        result = response.json()
        stage = 'decoding generated image'
        if google:
            usage = result.get('usageMetadata') or {}
            images = [pixels(base64.b64decode(part['inlineData']['data']))
                      for candidate in result.get('candidates', [])
                      for part in candidate.get('content', {}).get('parts', [])
                      if not part.get('thought') and part.get('inlineData', {}).get('mimeType','').startswith('image/')]
            status = 'Google returned no image. Check prompt and safety restrictions.'
        else:
            usage = result.get('usage') or {}
            images = [pixels(base64.b64decode(item['b64_json'])) for item in result['data']]
        if images:
            stage = 'saving generated image'
            with db(folder) as con:
                for img in images:
                    store(con,asset,img,'Generated',job)
            status = 'Complete'
            if params['background'] == 'transparent' and any(img.getextrema()[3][0] == 255 for img in images):
                status = 'Saved, but the provider returned an opaque image.'
    except requests.RequestException:
        status = 'Connection failed. Check provider usage before retrying.'
    except Exception as exc:
        status = f'Failed while {stage} ({type(exc).__name__}). Check provider usage before retrying.'
        if result is not None:
            try:
                path = folder/f'failed-job-{job}.json'
                with open(path, 'x', encoding='utf-8', opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
                    json.dump(result, file)
                status += f' Response saved on server as {path.name}.'
            except OSError:
                status += ' Could not save provider response.'
        app.logger.error('Image job %s: %s', job, status)
    finally:
        with db(folder) as con:
            con.execute('UPDATE jobs SET status=?,cost=?,usage=? WHERE id=?',
                        (status,None if google or custom else estimate(usage),json.dumps(usage),job))
