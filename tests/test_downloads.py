import hashlib,time,json
import httpx
from fastapi.testclient import TestClient
from app.main import create_app
from app.downloads import Source,allowed
from app.db import connect,migrate
from app.config import Config
from test_review import model

DATA=b'example model bytes'*1000
HASH=hashlib.sha256(DATA).hexdigest()
URL='https://civitai.com/api/download/models/10'
def transport(data=DATA,seen=None):
    def handler(r):
        if seen is not None:seen.append(r)
        if r.url.path=='/api/v1/models/123':return httpx.Response(200,json={'id':123,'modelVersions':[{'id':10,'files':[{'id':20,'name':'example.safetensors','hashes':{'SHA256':HASH},'downloadUrl':URL}]}]})
        if r.url.host=='civitai.com':return httpx.Response(307,headers={'Location':'https://b2.civitai.com/file/example?signature=secret'})
        offset=int(r.headers.get('Range','bytes=0-')[6:-1]);headers={'Content-Type':'application/octet-stream'}
        if offset:headers['Content-Range']=f'bytes {offset}-{len(data)-1}/{len(data)}'
        return httpx.Response(206 if offset else 200,content=data[offset:],headers=headers)
    return httpx.MockTransport(handler)
def approve(c):
    m=model();m['versions'][0]['files'][0]['sha256']=HASH
    w=c.get('/api/review').json();w['models']=[m];w=c.post('/api/review/generate',json=w).json();return c.post('/api/review/approve',json=w).json()
def wait_job(c,jid,status):
    for _ in range(100):
        j=next(j for j in c.get('/api/jobs').json() if j['id']==jid)
        if j['status']==status:return j
        if j['status']=='failed' and status!='failed':raise AssertionError(j)
        time.sleep(.05)
    raise AssertionError(j)
def test_stage_and_duplicate(tmp_path,monkeypatch):
    monkeypatch.setenv('CAM_CIVITAI_TOKEN','private-token');seen=[]
    with TestClient(create_app(tmp_path,Source(transport(seen=seen)))) as c:
        assert c.post('/api/jobs/enqueue',json={'revision':0}).status_code==409
        w=approve(c);r=c.post('/api/jobs/enqueue',json={'revision':w['revision']});assert r.status_code==200,r.text
        jid=r.json()['job_ids'][0];assert c.post('/api/jobs/enqueue',json={'revision':w['revision']}).json()['job_ids']==[jid]
        j=wait_job(c,jid,'staged');assert j['sha256']==HASH;assert (tmp_path/'downloads/temporary'/f'{jid}.verified').read_bytes()==DATA
        assert c.get('/api/dashboard').json()['files']==0
        assert all('Authorization' not in r.headers for r in seen if r.url.host!='civitai.com')
        assert 'signature=secret' not in str(c.get('/api/history').json())
        w=approve(c);jid2=c.post('/api/jobs/enqueue',json={'revision':w['revision']}).json()['job_ids'][0];wait_job(c,jid2,'skipped_duplicate')
def test_bad_hash(tmp_path):
    with TestClient(create_app(tmp_path,Source(transport(DATA+b'bad')))) as c:
        w=approve(c);jid=c.post('/api/jobs/enqueue',json={'revision':w['revision']}).json()['job_ids'][0];j=wait_job(c,jid,'failed');assert 'SHA256 mismatch' in j['error_message'];assert not (tmp_path/'downloads/temporary'/f'{jid}.verified').exists()
def test_recovery_resume(tmp_path):
    cfg=Config(tmp_path);migrate(cfg.db);seen=[]
    # Pause the scheduler by creating the queued record before startup.
    with TestClient(create_app(tmp_path,Source(transport()))) as c:
        w=approve(c)
    with connect(cfg.db) as db:
        m=w['models'][0];f=m['versions'][0]['files'][0];jid=db.execute("INSERT INTO download_jobs(status) VALUES ('running')").lastrowid
        db.execute('INSERT INTO staged_downloads(job_id,revision,source_model_id,source_version_id,source_file_id,filename,snapshot) VALUES (?,?,?,?,?,?,?)',(jid,w['revision'],'123','10','20',f['name'],json.dumps({'file':f})))
    (tmp_path/'downloads/temporary'/f'{jid}.part').write_bytes(DATA[:100])
    with TestClient(create_app(tmp_path,Source(transport(seen=seen)))) as c:
        assert c.get('/api/jobs').json()[0]['status']=='paused';assert c.post(f'/api/jobs/{jid}/resume').status_code==200
        wait_job(c,jid,'staged');assert any(r.headers.get('Range')=='bytes=100-' for r in seen)
def test_redirect_allowlist():
    assert allowed('https://b2.civitai.com/file')
    for u in ['http://civitai.com','https://civitai.com.evil.test','https://127.0.0.1','https://user@civitai.com','https://civitai.red.evil.test']:
        assert not allowed(u)


def test_red_download(tmp_path,monkeypatch):
    monkeypatch.setenv('CAM_CIVITAI_TOKEN','test-token');seen=[]
    with TestClient(create_app(tmp_path,Source(transport(seen=seen)))) as c:
        m=model();m['source_url']='https://civitai.red/models/123';m['versions'][0]['files'][0]['sha256']=HASH
        w=c.get('/api/review').json();w['models']=[m];w=c.post('/api/review/generate',json=w).json();w=c.post('/api/review/approve',json=w).json()
        r=c.post('/api/jobs/enqueue',json={'revision':w['revision']});assert r.status_code==200,r.text
        wait_job(c,r.json()['job_ids'][0],'staged')
        assert seen[0].url.host=='civitai.red' and seen[0].headers['Authorization']=='Bearer test-token'
        assert any(r.url.host=='civitai.com' for r in seen)
        assert all('Authorization' not in r.headers for r in seen if r.url.host=='b2.civitai.com')
