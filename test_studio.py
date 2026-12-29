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
        self.assertFalse((app.data/'google').exists())
        self.assertEqual((app.data/'openai').read_text(),'openai-test')
        post('/key',key='')

    def test_google_diagnostics(self):
        client = app.app.test_client()
        auth = ('admin','secret')
        def post(path, **data):
            return client.post(path, auth=auth, headers={'X-Studio':'1'}, data=data)
        post('/key',provider='google',key='private-example')
        self.addCleanup((app.data/'google').unlink, missing_ok=True)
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
        self.assertEqual(client.get('/export.json').status_code,401)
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
                direct = client.get('/export.json',auth=auth).json
                self.assertEqual(direct['assets'],info['assets'])
                self.assertEqual(direct['project'],app.default_id)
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

    def test_resource_lifecycle(self):
        import json
        with tempfile.TemporaryDirectory() as directory, patch.object(app,'data',Path(directory)), patch.object(app,'source',Path(directory)):
            folder=Path(directory)
            (folder/'cities').mkdir()
            base=[['Creatures','wolf','Wolf','','nature',{'power':2}],
                  ['Heroes','mage','Mage','','caster'],['Buildings','mill','Mill','','']]
            (folder/'catalog.json').write_text(json.dumps(base))
            app.setup()
            client=app.app.test_client()
            auth=('admin','secret')
            def post(path,**kwargs):
                return client.post(path,auth=auth,headers={'X-Studio':'1'},**kwargs)
            def assets():
                return {a['id']:a for a in client.get('/api',auth=auth).json['assets']}
            def edit(op,**values):
                return post('/resources',data=dict(op=op,**values))
            for category in app.groups:
                created=edit('create',category=category,slug='custom',name='Custom')
                self.assertEqual(created.status_code,200)
                key=created.json['id']
                self.assertEqual(edit('create',category=category,slug='custom',name='Copy').status_code,409)
                self.assertEqual(edit('update',id=key,name='New name').status_code,200)
                self.assertEqual(edit('delete',id=key).status_code,200)
                self.assertEqual(assets()[key]['archived'],'Studio')
                self.assertEqual(edit('restore',id=key).status_code,200)
                self.assertEqual(assets()[key]['name'],'New name')
            self.assertEqual(edit('create',category='Heroes',slug='../bad',name='X').status_code,400)
            image=app.png(Image.new('RGBA',(4,4)))
            wolf='/asset/Creatures-wolf'
            version=post(wolf,data=dict(op='upload',file=(io.BytesIO(image),'w.png'))).json[0]['id']
            post(wolf,data=dict(op='save',prompt='Howling'))
            edit('delete',id='Heroes-mage')
            changed=[['Creatures','bear','Bear','','nature'],*base[1:]]
            self.assertEqual(post('/catalog?apply=1',json=base[:1]).status_code,400)
            self.assertEqual(post('/catalog?apply=1',json=base+base).status_code,400)
            self.assertEqual(len(post('/catalog',json=changed).json['changes']),2)
            self.assertNotIn('Creatures-bear',assets())
            result=post('/catalog?apply=1',json=changed).json
            self.assertEqual(result['counts']['Creatures'],2)
            self.assertEqual(assets()['Creatures-wolf']['archived'],'Godot')
            self.assertEqual(post(wolf,data=dict(op='save',prompt='No')).status_code,409)
            self.assertEqual(client.get('/export.zip',auth=auth).status_code,409)
            app.setup()
            self.assertTrue(assets()['Creatures-wolf']['absent'])
            base[0][5]['power']=3
            result=post('/catalog?apply=1',json=base).json
            self.assertIn('power',str(result['changes']))
            self.assertEqual(post('/catalog',json=base).json['changes'],[])
            restored=assets()['Creatures-wolf']
            self.assertEqual((restored['archived'],restored['current'],restored['prompt']),('',version,'Howling'))
            self.assertEqual(assets()['Heroes-mage']['archived'],'Studio')
            self.assertIn('Removed from Godot',str(client.get('/changes',auth=auth).json))

    def test_project_isolation(self):
        import zipfile
        import json
        with tempfile.TemporaryDirectory() as directory, patch.object(app,'data',Path(directory)):
            app.setup()
            client=app.app.test_client()
            auth=('admin','secret')
            def get(path,project):
                return client.get(path,auth=auth,query_string={'project':project})
            def post(path,project,**fields):
                return client.post(path,auth=auth,query_string={'project':project},
                                   headers={'X-Studio':'1'},data=fields)
            def create(slug):
                return post('/projects',app.default_id,name='Game '+slug,slug=slug,
                            categories='Characters, Icons',style='Watercolor')
            self.assertEqual(create('../bad').status_code,400)
            self.assertEqual(get('/api','missing').status_code,404)
            original=get('/api',app.default_id).json
            images={}
            for slug,color in [('sky','blue'),('woods','green')]:
                self.assertEqual(create(slug).status_code,201)
                self.assertEqual(create(slug).status_code,409)
                overview=get('/api',slug).json
                self.assertEqual(overview['assets'],[])
                self.assertFalse(overview['key'])
                self.assertEqual(post('/catalog',slug).status_code,409)
                self.assertEqual(post('/resources',slug,op='create',slug='fox',category='Icons',name='Fox').status_code,200)
                images[slug]=app.png(Image.new('RGBA',(8,8),color))
                response=post('/asset/Icons-fox',slug,op='upload',file=(io.BytesIO(images[slug]),'fox.png'))
                self.assertEqual(response.json[0]['id'],1)
                post('/key',slug,key='test-'+slug)
            for slug,image in images.items():
                self.assertEqual(get('/image/1',slug).data,image)
                response=get('/export.zip',slug)
                with zipfile.ZipFile(io.BytesIO(response.data)) as export:
                    self.assertEqual(export.read('scripts/studio_art/icons/fox.png'),image)
                    self.assertEqual(json.loads(export.read('scripts/studio_art/manifest.json'))['project'],slug)
                response.close()
            response=Mock(status_code=200)
            response.json.return_value={'data':[{'b64_json':base64.b64encode(images['sky'])}]}
            with patch('app.requests.post',return_value=response) as provider:
                post('/asset/Icons-fox','sky',op='generate',prompt='A fox',n=1,ref=1,
                     model=app.models[0],quality='low',size='1024x1024',background='opaque')
                self.assertEqual(get('/api','woods').json['jobs'],[])
                app.pool.submit(lambda:None).result(timeout=5)
                self.assertEqual(provider.call_args.kwargs['headers']['Authorization'],'Bearer test-sky')
                self.assertEqual(provider.call_args.kwargs['files']['image'][1],images['sky'])
            self.assertEqual(get('/api','sky').json['jobs'][0]['status'],'Complete')
            self.assertEqual(get('/image/2','woods').status_code,404)
            self.assertEqual(get('/api',app.default_id).json['assets'],original['assets'])
            self.assertFalse(get('/api',app.default_id).json['key'])

    def test_publish_snapshot(self):
        import json
        with tempfile.TemporaryDirectory() as directory, patch.object(app,'data',Path(directory)):
            app.setup()
            client=app.app.test_client()
            auth=('admin','secret')
            headers={'X-Studio':'1'}
            def post(path,**fields):
                return client.post(path,auth=auth,headers=headers,data=fields)
            self.assertEqual(client.get('/publish').status_code,401)
            post('/projects',slug='other',categories='Heroes',name='Other')
            self.assertEqual(client.get('/publish?project=other',auth=auth).status_code,403)
            queue=Path(directory)/'publish'
            queue.mkdir()
            (queue/'ready.json').write_text(json.dumps(dict(roster=['Heroes-a','Heroes-b'],sprites={'Heroes-b':'old'})))
            def review():
                return client.get('/publish',auth=auth).json
            old=review()
            image=app.png(Image.new('RGBA',(5,5),'red'))
            post('/asset/Heroes-a',op='upload',file=(io.BytesIO(image),'a.png'))
            self.assertEqual(post('/publish',token=old['token']).status_code,409)
            current=review()
            self.assertEqual(current['removed'],['Heroes-b'])
            self.assertEqual(current['changed'][0]['id'],'Heroes-a')
            self.assertEqual(post('/publish',token=current['token']).status_code,202)
            self.assertTrue(review()['running'])
            self.assertEqual(post('/publish',token=current['token']).status_code,409)
            post('/asset/Heroes-a',op='upload',file=(io.BytesIO(app.png(Image.new('RGBA',(4,4)))),'new.png'))
            self.assertEqual((queue/'pending/Heroes-a.png').read_bytes(),image)

    def test_publish_rollback(self):
        import publisher
        import json
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            state,live,pending,web=[root/i for i in ['state','live','pending','web']]
            for d in [state,live,pending,web]:
                d.mkdir()
            for name in publisher.files:
                (live/name).write_bytes(b'previous')
                (web/name).write_bytes(b'new')
            release={'pack':publisher.checksum(live/'index.pck'),'sprites':{}}
            (pending/'selection.json').write_text(json.dumps({'Heroes-a':'digest'}))
            with patch.multiple(publisher,state=state,live=live,pending=pending,queue=root), \
                 patch.object(publisher,'build',return_value=web), \
                 patch.object(publisher,'verify_live',side_effect=[ValueError('mismatch'),None]):
                with self.assertRaisesRegex(ValueError,'mismatch'):
                    publisher.publish(release,{'Heroes-a'})
                publisher.restore()
                for name in publisher.files:
                    self.assertEqual((live/name).read_bytes(),b'previous')
                self.assertEqual(json.loads((state/'release.json').read_text()),release)
