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


def test_documented_cache_and_redirect_security(tmp_path):
    from app.media import fetch_image
    from app.downloads import DownloadError
    import pytest
    seen=[]
    def handler(r):
        seen.append(r)
        if r.url.host=='image.civitai.com':
            return httpx.Response(302,headers={'Location':'https://imagecache.civitai.com/test.png'})
        b=io.BytesIO();Image.new('RGB',(12,12),'red').save(b,'PNG')
        return httpx.Response(200,content=b.getvalue())
    source=Source(httpx.MockTransport(handler))
    out=tmp_path/'image.bin'
    fetch_image(source,'https://image.civitai.com/test.png',out)
    assert out.is_file() and len(seen)==2
    assert all('authorization' not in r.headers for r in seen)
    assert image_allowed('https://imagecache.civitai.com/test')
    for url in ['http://imagecache.civitai.com/test','https://imagecache.civitai.com.evil.test/test','https://imagecache.civitai.com:444/test','https://user:secret@imagecache.civitai.com/test','https://127.0.0.1/test']:
        assert not image_allowed(url)
    with pytest.raises(DownloadError) as error:
        fetch_image(source,'https://unknown.example/path?token=SECRET',out)
    assert 'unknown.example' in str(error.value) and 'SECRET' not in str(error.value)
    assert len(seen)==2
    def bad_redirect(r):
        return httpx.Response(302,headers={'Location':'https://unknown.example/path?token=SECRET'})
    with pytest.raises(DownloadError,match='unknown.example'):
        fetch_image(Source(httpx.MockTransport(bad_redirect)),'https://imagecache.civitai.com/test',out)


def test_blob_preview_host(tmp_path):
    from app.media import fetch_image
    from app.downloads import DownloadError
    import pytest
    seen=[]
    def handler(r):
        seen.append(r)
        if r.url.host=='image.civitai.com':
            return httpx.Response(302,headers={'Location':'https://blobs-b2.civitai.com/preview.png?signature=example'})
        b=io.BytesIO();Image.new('RGB',(12,12),'blue').save(b,'PNG')
        return httpx.Response(200,content=b.getvalue())
    source=Source(httpx.MockTransport(handler))
    out=tmp_path/'image.bin'
    fetch_image(source,'https://image.civitai.com/preview.png',out)
    fetch_image(source,'https://blobs-b2.civitai.com/preview.png',out)
    assert out.is_file() and len(seen)==3
    assert all('authorization' not in r.headers for r in seen)
    for url in ['http://blobs-b2.civitai.com/test','https://blobs-b2.civitai.com.evil.test/test','https://blobs-b2.civitai.com:444/test','https://user:secret@blobs-b2.civitai.com/test']:
        assert not image_allowed(url)
    def bad_redirect(r):
        return httpx.Response(302,headers={'Location':'https://unknown.example/path?token=SECRET'})
    with pytest.raises(DownloadError,match='unknown.example'):
        fetch_image(Source(httpx.MockTransport(bad_redirect)),'https://blobs-b2.civitai.com/test',out)

def test_measured_progress_and_hash(tmp_path):
    from app.downloads import digest,Engine
    from app.config import Config
    import hashlib
    p=tmp_path/'sample';p.write_bytes(b'x'*5000000);seen=[]
    assert digest(p,lambda n,total:seen.append((n,total)))==hashlib.sha256(p.read_bytes()).hexdigest()
    assert seen[-1]==(5000000,5000000)
    e=Engine(Config(tmp_path/'data'));e.report(1,'encoding_webp');assert e.progress_info(1)=={'stage':'encoding_webp','done':None,'total':None}
    e.report(1,'copying_model',25,100);assert e.progress_info(1)['done']==25;e.pool.shutdown()
