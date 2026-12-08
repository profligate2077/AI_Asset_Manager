import httpx, pytest
from app.provider import parse_ref,validate_batch,CivitaiProvider
from app.main import create_app
from fastapi.testclient import TestClient

def test_batch():
    rows=validate_batch('https://civitai.red/models/123/foo?modelVersionId=7\nhttps://civitai.red/models/123/bar?modelVersionId=7\nhttps://civitai.red/models/123?modelVersionId=8\nhttps://evil.example/models/123\n123')
    assert [r['status'] for r in rows]==['valid','duplicate','valid','invalid','valid']
    assert rows[2]['repeated_model']
    assert parse_ref('123').host=='civitai.com'

@pytest.mark.parametrize('url',['http://civitai.com/models/1','https://civitai.com.evil.test/models/1','https://civitai.com/models/1?token=secret','https://civitai.com/models/1?modelVersionId=2&modelVersionId=3','https://user@civitai.com/models/1'])
def test_bad_url(url):
    with pytest.raises(ValueError): parse_ref(url)

@pytest.mark.parametrize("host",["civitai.com","civitai.red"])
def test_provider(host):
    def handler(request):
        assert str(request.url)==f'https://{host}/api/v1/models/123'
        assert request.headers['Authorization']=='Bearer test-token'
        return httpx.Response(200,json={'id':123,'name':'Test','modelVersions':[{'id':7,'name':'v1','files':[{'id':9,'name':'test.safetensors','primary':True}],'images':[{'id':8,'url':'https://example.com/a.jpg'}]}]})
    p=CivitaiProvider('test-token',httpx.MockTransport(handler))
    m=p.fetch(parse_ref(f'https://{host}/models/123?modelVersionId=7'))
    assert m['requested_version']=='7' and m['creator'] is None
    assert m['versions'][0]['files'][0]['primary'] and len(m['versions'][0]['previews'])==1
    assert m['source_url'].startswith('https://'+host)

@pytest.mark.parametrize('status',[401,403,429,302,500])
def test_errors(status):
    p=CivitaiProvider(transport=httpx.MockTransport(lambda r:httpx.Response(status)))
    with pytest.raises(ValueError): p.fetch(parse_ref('123'))

def test_routes(tmp_path,monkeypatch):
    monkeypatch.setenv("CAM_CIVITAI_TOKEN","test-token")
    monkeypatch.setattr(CivitaiProvider,"fetch",lambda self,ref: {"name":"Test","source_url":ref.url,"versions":[]})
    with TestClient(create_app(tmp_path)) as c:
        assert c.post('/api/import/validate',json={'text':'123'}).json()[0]['status']=='valid'
        assert c.post('/api/import/retrieve',json={'text':'https://civitai.red/models/123'}).status_code==200
        assert c.post('/api/credentials/test',json={'text':'https://civitai.red/models/123'}).json()['name']=='Test'
        assert c.get('/api/credentials').status_code==200
