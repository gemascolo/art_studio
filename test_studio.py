import base64
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from PIL import Image

temp = tempfile.TemporaryDirectory()
root = Path(temp.name)
(root/'password').write_text('secret')
(root/'catalog.json').write_text('[["Heroes","a","A","",""],["Heroes","b","B","",""]]')
(root/'cities').mkdir()
os.environ.update(STUDIO_DATA=temp.name, STUDIO_SOURCE=temp.name)
import app


class StudioTest(unittest.TestCase):
    def test_workflow(self):
        client = app.app.test_client()
        self.assertEqual(client.get('/api').status_code,401)
        auth = ('admin','secret')
        self.assertEqual(client.post('/key',auth=auth).status_code,403)
        def post(path='/asset/Heroes-a',code=200,**data):
            r=client.post(path,data=data,headers={'X-Studio':'1'},auth=auth)
            self.assertEqual(r.status_code,code,r.data)
            return r.json

        def overview():
            return client.get('/api',auth=auth).json

        image = app.png(Image.new('RGBA',(8,8)))
        post(op='upload',file=(io.BytesIO(b'bad'),'foo.png'),code=400)
        uploaded=post(op='upload',file=(io.BytesIO(image),'a.png'))[0]['id']
        post('/asset/Heroes-b',op='select',v=uploaded,code=400)
        ref=post(op='reference',file=(io.BytesIO(image),'b.png'))[0]['id']
        self.assertEqual(overview()['assets'][0]['current'],uploaded)
        params=dict(op='generate',prompt='Original artwork',n=2,model=app.models[0],
                    quality='low',size='1024x1024',background='transparent')
        post(**params,code=409)
        post('/key',key='fake-key')
        self.assertNotIn('fake-key',str(overview()))
        response=Mock(status_code=200)
        response.json.return_value=dict(data=[{'b64_json':base64.b64encode(image)}]*2,
            usage=dict(input_tokens_details=dict(text_tokens=10),output_tokens=100))
        with patch('app.requests.post',return_value=response) as provider:
            for reference in ['',ref]:
                post(**params,ref=reference)
                app.pool.submit(lambda: None).result(timeout=5)
                self.assertTrue(provider.call_args.args[0].endswith('edits' if reference else 'generations'))
                job=overview()['jobs'][0]
                self.assertEqual(job['status'],'Complete')
                self.assertAlmostEqual(job['cost'],0.00305)
            response.status_code=429
            post(**params)
            app.pool.submit(lambda: None).result(timeout=5)
            self.assertIn('quota',overview()['jobs'][0]['status'])
        self.assertEqual(overview()['assets'][0]['total'],5)
        generated=client.get('/asset/Heroes-a',auth=auth).json[0]['id']
        post(op='select',v=generated)
        app.setup()
        self.assertEqual(overview()['assets'][0]['current'],generated)
        post(op='select',v=uploaded)
        self.assertEqual(overview()['assets'][0]['current'],uploaded)
        post('/key',key='')
        self.assertFalse(overview()['key'])

    def test_google(self):
        client = app.app.test_client()
        auth = ('admin','secret')
        def post(path, **data):
            return client.post(path, auth=auth, headers={'X-Studio':'1'}, data=data)
        path = '/asset/Heroes-b'
        params = dict(op='generate', model=app.google_model, prompt='A castle',
                      size='1536x1024', quality='auto', background='opaque', n=1)
        post('/key',provider='openai',key='openai-test')
        self.assertEqual(post(path,**params).status_code,409)
        self.assertEqual(post('/key',provider='google',key='google-test').status_code,200)
        overview = client.get('/api',auth=auth)
        self.assertTrue(overview.json['googleKey'])
        self.assertNotIn(b'google-test',overview.data)
        self.assertEqual(post(path,**dict(params,n=2)).status_code,400)
        image = app.png(Image.new('RGBA',(8,8)))
        source = '/asset/Heroes-a'
        ref = post(source,op='reference',file=(io.BytesIO(image),'b.png')).json[0]['id']
        library = client.get('/api',auth=auth).json['library']
        self.assertIn(dict(id=ref,asset='Heroes-a',kind='Reference'),library)
        self.assertEqual(post(path,ref=999999,**params).status_code,400)
        before = client.get(source,auth=auth).json
        inline = dict(mimeType='image/png',data=base64.b64encode(image).decode())
        jpeg = io.BytesIO()
        Image.new('RGB',(32,24)).save(jpeg,'JPEG')
        output = dict(mimeType='image/jpeg',data=base64.b64encode(jpeg.getvalue()).decode())
        response = Mock(status_code=200)
        response.json.return_value = dict(candidates=[dict(content=dict(parts=[dict(inlineData=output)]))],
                                          usageMetadata=dict(totalTokenCount=20))
        with patch('app.requests.post',return_value=response) as provider:
            for reference in ['',ref,None]:
                if reference is None:
                    response.json.return_value = {'promptFeedback':{'blockReason':'SAFETY'}}
                self.assertEqual(post(path,ref=reference or '',**params).status_code,200)
                app.pool.submit(lambda: None).result(timeout=5)
                call = provider.call_args
                self.assertTrue(call.args[0].endswith(app.google_model+':generateContent'))
                self.assertEqual(call.kwargs['headers'],{'x-goog-api-key':'google-test'})
                body = call.kwargs['json']
                self.assertEqual(body['generationConfig']['imageConfig']['aspectRatio'],'3:2')
                parts = body['contents'][0]['parts']
                self.assertEqual(parts,[{'text':'A castle'}]+([{'inlineData':inline}] if reference else []))
                job = client.get('/api',auth=auth).json['jobs'][0]
                self.assertIn('no image' if reference is None else 'Complete',job['status'])
                self.assertIsNone(job['cost'])
        self.assertEqual(client.get(source,auth=auth).json,before)
        versions = client.get(path,auth=auth).json
        self.assertEqual((versions[0]['kind'],versions[0]['w'],versions[0]['h']),('Generated',32,24))
        sprite = Image.new('RGBA',(8,8))
        sprite.putpixel((4,4),(80,40,10,255))
        response.json.return_value = dict(candidates=[dict(content=dict(parts=[dict(inlineData={
            'mimeType':'image/png','data':base64.b64encode(app.png(sprite)).decode()})]))])
        transparent = dict(params,background='transparent')
        self.assertEqual(post(path,**transparent).status_code,400)
        with patch('app.requests.post',return_value=response) as provider:
            transparent['model'] = 'gemini-nano-banana-3'
            self.assertEqual(post(path,**transparent).status_code,200)
            app.pool.submit(lambda:None).result(timeout=5)
            config = provider.call_args.kwargs['json']['generationConfig']['imageConfig']
            self.assertEqual(config['background'],'TRANSPARENT')
            version = client.get(path,auth=auth).json[0]['id']
            downloaded = client.get('/image/'+str(version),auth=auth).data
            self.assertEqual(app.pixels(downloaded).tobytes(),sprite.tobytes())
        output['data'] = 'YmFk'
        response.json.return_value = dict(candidates=[dict(content=dict(parts=[dict(inlineData=output)]))])
        with patch('app.requests.post',return_value=response), self.assertLogs(app.app.logger,level='ERROR'):
            post(path,**params)
            app.pool.submit(lambda:None).result(timeout=5)
        failed = client.get('/api',auth=auth).json['jobs'][0]
        backup = root/f"failed-job-{failed['id']}.json"
        self.assertIn(backup.name, failed['status'])
        self.assertEqual(backup.stat().st_mode & 0o777,0o600)
        self.assertEqual(app.json.loads(backup.read_text()),response.json.return_value)
        post('/key',provider='google',key='')
        self.assertFalse(app.keys['google'].exists())
        self.assertEqual(app.key_path.read_text(),'openai-test')
        post('/key',key='')

    def test_google_diagnostics(self):
        client = app.app.test_client()
        auth = ('admin','secret')
        def post(path, **data):
            return client.post(path, auth=auth, headers={'X-Studio':'1'}, data=data)
        post('/key',provider='google',key='private-example')
        self.addCleanup(app.keys['google'].unlink, missing_ok=True)
        response = Mock(status_code=200,headers={})
        response.json.return_value = {'models': [
            {'name':'models/'+m,'supportedGenerationMethods':['generateContent']}
            for m in app.google_models]}
        with patch('app.requests.get',return_value=response):
            self.assertEqual(len(post('/key/google/test').json['models']),6)
        response.status_code = 429
        response.json.return_value = {'error':{'message':'Quota exceeded private-example',
            'details':[{'violations':[{'quotaId':'RequestsPerDay','quotaValue':0}]},
                       {'retryDelay':'12.4s'}]}}
        with patch('app.requests.post',return_value=response) as provider:
            for model in app.google_models:
                r = post('/asset/Heroes-b',op='generate',model=model,prompt='Forest',
                         size='1024x1024',quality='auto',background='opaque',n=1)
                self.assertEqual(r.status_code,200)
                app.pool.submit(lambda:None).result(timeout=5)
                self.assertTrue(provider.call_args.args[0].endswith(model+':generateContent'))
                job = client.get('/api',auth=auth).json['jobs'][0]
                self.assertIn('RequestsPerDay',job['status'])
                self.assertNotIn('private-example',str(job))
                self.assertIn('retryAt',job['usage'])
        self.assertEqual(provider.call_count,6)

    def test_export_game(self):
        import json
        import zipfile
        from import_art import install
        client = app.app.test_client()
        auth = ('admin','secret')
        self.assertEqual(client.get('/export.zip').status_code,401)
        with tempfile.TemporaryDirectory() as directory, patch.object(app,'data',Path(directory)):
            app.setup()
            self.assertEqual(client.get('/export.zip',auth=auth).status_code,409)
            image = Image.new('RGBA',(8,8),(200,5,50,180))
            with app.db() as con:
                job = con.execute("INSERT INTO jobs(asset,status,params) VALUES(?,?,?)",
                                  ('Heroes-a','Complete','{"model":"sample","prompt":"private"}')).lastrowid
                v = app.store(con,'Heroes-a',image,'Generated',job)
                app.store(con,'Heroes-a',image,'Reference')
                app.store(con,'Heroes-a',image,'Generated',job)
                con.execute('UPDATE assets SET current=? WHERE id=?',(v,'Heroes-a'))
                game = app.store(con,'Heroes-b',image,'Game')
                con.execute('UPDATE assets SET current=? WHERE id=?',(game,'Heroes-b'))
            response = client.get('/export.zip',auth=auth)
            self.assertEqual(response.status_code,200)
            archive = io.BytesIO(response.data)
            response.close()
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(len(z.namelist()),2)
                info = json.loads(z.read('scripts/studio_art/manifest.json'))
                self.assertNotIn('private',str(info))
                self.assertEqual(info['assets'][0]['version'],v)
                self.assertEqual(info['assets'][0]['model'],'sample')
            project = Path(directory)
            (project/'project.godot').touch()
            self.assertEqual(install(archive,project),1)
            self.assertEqual(install(archive,project),0)
            sprite = project/'scripts/studio_art/heroes/a.png'
            self.assertEqual(sprite.read_bytes(),app.png(image))
            sprite.write_bytes(b'local edit')
            with self.assertRaisesRegex(ValueError,'Local edits'):
                install(archive,project)
            self.assertEqual(sprite.read_bytes(),b'local edit')
