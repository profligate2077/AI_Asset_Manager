import io
import httpx
from PIL import Image
from fastapi.testclient import TestClient
from app.main import create_app
from app.downloads import Source
from app.media import image_allowed
from test_downloads import approve,wait_job,transport

def test_media_install(tmp_path):
    root=tmp_path/'forge';root.mkdir();seen=[];base=transport()
    def handler(r):
        seen.append(r)
        if r.url.host=='image.civitai.com':
            b=io.BytesIO();Image.new('RGB',(120,80),'red' if r.url.path=='/1.png' else 'blue').save(b,'PNG');return httpx.Response(200,content=b.getvalue())
        response=base.handle_request(r)
        if r.url.path=='/api/v1/models/123':
            m=response.json();m['modelVersions'][0]['images']=[{'url':'https://image.civitai.com/1.png'},{'url':'https://image.civitai.com/2.png'}];return httpx.Response(200,json=m)
        return response
    source=Source(httpx.MockTransport(handler))
    with TestClient(create_app(tmp_path/'data',source)) as c:
        s=c.get('/api/settings').json();s['model_root']=str(root);assert c.put('/api/settings',json=s).status_code==200
        w=approve(c);jid=c.post('/api/jobs/enqueue',json={'revision':w['revision']}).json()['job_ids'][0];wait_job(c,jid,'staged')
    with TestClient(create_app(tmp_path/'data',source)) as c:
        before=sum(r.url.host=='b2.civitai.com' for r in seen)
        assert c.post(f'/api/media/{jid}/prepare').status_code==200
        wait_job(c,jid,'media_ready');r=c.get(f'/api/media/{jid}/preview');assert r.status_code==200
        with Image.open(io.BytesIO(r.content)) as im:
            assert im.size==(416,608) and im.n_frames==2 and im.info['loop']==0
            im.seek(0);im.load();assert im.info['duration']==1000
        assert c.post(f'/api/media/{jid}/install',json={'confirmed':False}).status_code==400
        from app.media import read_job,target
        from app.config import Config
        dest=target(Config(tmp_path/'data'),read_job(Config(tmp_path/'data'),jid));dest.parent.mkdir(parents=True);dest.write_bytes(b'existing')
        assert c.post(f'/api/media/{jid}/install',json={'confirmed':True}).status_code==200
        wait_job(c,jid,'install_failed');assert dest.read_bytes()==b'existing';assert not dest.with_suffix('.json').exists();dest.unlink()
        assert c.post(f'/api/media/{jid}/install',json={'confirmed':True}).status_code==200
        wait_job(c,jid,'completed');assert c.get('/api/dashboard').json()['files']==1
        model=next(root.rglob('*.safetensors'));assert model.with_suffix('.json').exists() and model.with_suffix('.webp').exists()
        assert not (tmp_path/'data/downloads/temporary'/f'{jid}.verified').exists()
        assert sum(r.url.host=='b2.civitai.com' for r in seen)==before

def test_image_hosts():
    assert image_allowed('https://image.civitai.com/test')
    assert not image_allowed('https://image.civitai.com.evil.test/test')
