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
from flask import Flask, abort, jsonify, request, send_file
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
key_path = data/'openai'
alternate = os.getenv('STUDIO_IMAGE_ENDPOINT','').rstrip('/')
alternate_model = os.getenv('STUDIO_IMAGE_MODEL','')
alternate_key = data/'alternate'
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
keys = {'openai': key_path, 'google': data/'google'}
if alternate:
    keys['alternate'] = alternate_key
    if not alternate.startswith('https://') or not alternate_model or alternate_model in models:
        raise ValueError('Provide a separate HTTPS Images API and distinct model name')
    models.append(alternate_model)


@contextmanager
def db():
    con = sqlite3.connect(data/'studio.db', timeout=15)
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
    for row in json.loads((source/'catalog.json').read_text()):
        yield row, None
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


def setup():
    with db() as con:
        con.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, category,name,race,tag,current INTEGER,prompt TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY,asset,kind,digest,w,h,raw BLOB,thumb BLOB,job,created DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,asset,params,ref,status,cost REAL,usage,created DEFAULT CURRENT_TIMESTAMP);
        UPDATE jobs SET status='Interrupted. Check billing before retrying.' WHERE status='Running';
        ''')
        for row, image in catalog():
            category, slug, name, race, tag = row
            asset = category+'-'+slug
            con.execute('''INSERT INTO assets(id,category,name,race,tag) VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,race=excluded.race,tag=excluded.tag''',
                (asset,category,name,race,tag))
            if image:
                version = store(con,asset,image,'Game')
                if version:
                    con.execute("""UPDATE assets SET current=? WHERE id=? AND
                      (current IS NULL OR current IN (SELECT id FROM versions WHERE kind='Game'))""",(version,asset))


setup()


@app.before_request
def auth():
    user = request.authorization
    if not user or user.type != 'basic' or user.username != 'admin' or not hmac.compare_digest(
            (user.password or '').encode(), password.encode()):
        return 'Sign in to Art Studio',401,{'WWW-Authenticate':'Basic realm="Art Studio"'}
    if request.method == 'POST' and request.headers.get('X-Studio') != '1':
        abort(403)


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
        assets = rows(con,'''SELECT a.*,coalesce(v.kind,'Missing') status,
            (SELECT count(*) FROM versions WHERE asset=a.id AND kind!='Reference') total
            FROM assets a LEFT JOIN versions v ON v.id=a.current ORDER BY a.rowid''')
        jobs = rows(con,'SELECT * FROM jobs ORDER BY id DESC')
        library = rows(con,'''SELECT v.id,v.asset,v.kind FROM versions v
            JOIN assets a ON a.id=v.asset ORDER BY a.name, v.id DESC''')
        return jsonify(revision=revision,assets=assets,library=library,jobs=jobs,key=key_path.exists(),models=models,
                       googleModels=google_models,serverTime=time.time(),googleKey=keys["google"].exists(),
                       alternate=alternate,alternateKey=alternate_key.exists(),alternateModel=alternate_model)


@app.get('/export.zip')
def export_game():
    # A single SELECT keeps the PNGs and manifest in the same SQLite snapshot.
    archive = tempfile.SpooledTemporaryFile(max_size=4 * 1024**2)
    entries = []
    try:
        with db() as con, zipfile.ZipFile(archive, 'w') as bundle:
            for row in con.execute("""
                SELECT a.id,a.category,v.id AS version,v.kind,v.digest,v.w,v.h,v.raw,
                       json_extract(j.params,'$.model') AS model
                FROM assets a JOIN versions v ON v.id=a.current AND v.asset=a.id
                LEFT JOIN jobs j ON j.id=v.job
                WHERE v.kind IN ('Upload','Generated') ORDER BY a.id
            """):
                category = row['category']
                slug = row['id'].removeprefix(category+'-')
                if not re.fullmatch('[A-Za-z]+',category) or not re.fullmatch('[A-Za-z0-9_-]+',slug):
                    abort(409, 'Invalid asset ID in selection.')
                path = f'scripts/studio_art/{category.lower()}/{slug}.png'
                if hashlib.sha256(row['raw']).hexdigest() != row['digest']:
                    abort(409, 'Image checksum mismatch for '+row['id'])
                bundle.writestr(path, row['raw'])
                entries.append(dict(id=row['id'], version=row['version'], kind=row['kind'],
                                    model=row['model'], width=row['w'], height=row['h'],
                                    sha256=row['digest'], path=path))
            if not entries:
                abort(409, 'Set a generated or uploaded version as current first.')
            manifest = dict(schema=1, revision=revision, exported=datetime.now(timezone.utc).isoformat(),
                            assets=entries)
            bundle.writestr('scripts/studio_art/manifest.json', json.dumps(manifest,indent=2))
        archive.seek(0)
        return send_file(archive, mimetype='application/zip', as_attachment=True,
                         download_name='master-of-battles-art.zip', conditional=False)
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
    path = keys.get(request.form.get('provider','openai'))
    if path is None:
        abort(400,'Unknown provider')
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
    if not keys[provider].exists():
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
    pool.submit(generate,job,asset,params,ref)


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
    if not keys['google'].exists():
        abort(409, 'Save a Google key first.')
    secret = keys['google'].read_text()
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


def generate(job,asset,params,ref):
    usage = {}
    result = None
    stage = 'preparing request'
    status = 'Failed to process result. Check provider usage before retrying.'
    try:
        google = params['model'] in google_models
        custom = alternate and params['model']==alternate_model
        raw = None
        if ref:
            with db() as con:
                raw = con.execute('SELECT raw FROM versions WHERE id=?',(ref,)).fetchone()[0]
        if google:
            headers = {'x-goog-api-key': keys['google'].read_text()}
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
            secret = alternate_key if custom else key_path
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
            with db() as con:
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
                path = data/f'failed-job-{job}.json'
                with open(path, 'x', encoding='utf-8', opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
                    json.dump(result, file)
                status += f' Response saved on server as {path.name}.'
            except OSError:
                status += ' Could not save provider response.'
        app.logger.error('Image job %s: %s', job, status)
    finally:
        with db() as con:
            con.execute('UPDATE jobs SET status=?,cost=?,usage=? WHERE id=?',
                        (status,None if google or custom else estimate(usage),json.dumps(usage),job))
