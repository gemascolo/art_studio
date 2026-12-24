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
