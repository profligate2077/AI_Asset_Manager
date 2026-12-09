"""Persistent per-file staging queue. Never writes into Forge directories."""
import hashlib, json, re, threading, time, uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, urljoin, parse_qs
from concurrent.futures import ThreadPoolExecutor
import httpx
from fastapi import HTTPException
from pydantic import BaseModel
from .db import connect
from .provider import parse_ref, get_token
from .review import Sidecar, destination, generate

class DownloadError(Exception): pass
class Interrupted(Exception): pass
class Transient(DownloadError):
    def __init__(self, message, delay=2): super().__init__(message); self.delay=delay

def digest(path, report=None):
    h=hashlib.sha256()
    n=0; total=path.stat().st_size; last=0
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b''):
            h.update(chunk);n+=len(chunk)
            if report and (time.monotonic()-last>=.5 or n==total):report(n,total);last=time.monotonic()
    return h.hexdigest()

def allowed(url):
    try:
        p=urlsplit(url); host=p.hostname or ''
        return p.scheme=='https' and not p.username and not p.password and p.port in (None,443) and (host in ('civitai.com','civitai.red','b2.civitai.com') or bool(re.fullmatch(r'civitai-delivery-worker-prod\.[a-f0-9]{32}\.r2\.cloudflarestorage\.com',host)))
    except ValueError:return False

class Source:
    def __init__(self, transport=None):self.transport=transport
    def client(self):return httpx.Client(timeout=httpx.Timeout(20,connect=10),follow_redirects=False,transport=self.transport,trust_env=False)
    def headers(self,url):
        token=get_token() if urlsplit(url).hostname in ('civitai.com','civitai.red') else None
        return {'Accept-Encoding':'identity', **({'Authorization':'Bearer '+token} if token else {})}
    def check(self,r):
        if r.status_code==429 or r.status_code>=500:
            delay=r.headers.get('Retry-After','2'); delay=int(delay) if delay.isdigit() else 60
            if delay>120:raise DownloadError('Server requested a long retry delay. Retry manually later.')
            raise Transient('Provider temporarily unavailable or rate limited.',max(2,delay))
        if r.status_code in (401,403):raise DownloadError('Access denied. Check credentials and source permissions.')
        if r.status_code not in (200,206):raise DownloadError(f'Unexpected HTTP status {r.status_code}.')
    def resolve(self,job):
        mid,vid,fid=(job[k] for k in ('source_model_id','source_version_id','source_file_id'))
        if not all(re.fullmatch(r'[1-9][0-9]{0,18}',x) for x in (mid,vid,fid)):raise DownloadError('Invalid source identifiers.')
        snap=json.loads(job['snapshot'])
        ref=parse_ref(snap.get('source_url') or mid)
        if ref.model_id!=mid:raise DownloadError('Source model mismatch.')
        url='https://'+ref.host+'/api/v1/models/'+mid
        with self.client() as c:
            r=c.get(url,headers=self.headers(url));self.check(r)
            try:
                m=r.json(); assert str(m['id'])==mid
                v=next(v for v in m['modelVersions'] if str(v['id'])==vid)
                f=next(f for f in v['files'] if str(f['id'])==fid)
                snap=json.loads(job['snapshot']); expected=snap['file']
                h=f['hashes']['SHA256'].lower(); url=f['downloadUrl']; p=urlsplit(url)
                if not re.fullmatch(r'[a-f0-9]{64}',h):raise ValueError()
                if f['name']!=job['filename'] or (expected.get('sha256') or '').lower()!=h:raise DownloadError('Source file changed or approved hash missing. Refresh and approve again.')
                if not allowed(url) or p.hostname not in ('civitai.com','civitai.red') or p.path!='/api/download/models/'+vid or set(parse_qs(p.query)) & {'token','apiKey','apikey'}:raise ValueError()
                # Ambiguous source links cannot safely select a particular file.
                if sum(x.get('downloadUrl')==url for x in v['files'])!=1:raise DownloadError('Provider file download link is ambiguous.')
                return url,h
            except (KeyError,TypeError,ValueError,StopIteration,AssertionError,AttributeError):raise DownloadError('File not found or source lacks a verifiable download link/hash.') from None
    @contextmanager
    def stream(self,url,offset):
        with self.client() as c:
            for _ in range(6):
                if not allowed(url):raise DownloadError('Unrecognized download host; redirect blocked.')
                headers=self.headers(url)
                if offset:headers['Range']=f'bytes={offset}-'
                with c.stream('GET',url,headers=headers) as r:
                    if r.status_code in (301,302,303,307,308):
                        url=urljoin(url,r.headers.get('Location',''));continue
                    if r.status_code==416 and offset:yield r;return
                    self.check(r);yield r;return
            raise DownloadError('Too many download redirects.')

class Engine:
    def __init__(self,cfg,source=None):
        self.cfg=cfg;self.source=source or Source();self.stop=threading.Event();self.pool=ThreadPoolExecutor(max_workers=16);self.active={};self.thread=None;self.finalize_lock=threading.Lock();self.stage_info={};self.stage_lock=threading.Lock()
    def start(self):
        with connect(self.cfg.db) as c:
            c.execute("UPDATE download_jobs SET status='paused',current_stage='interrupted' WHERE id IN (SELECT job_id FROM staged_downloads) AND status='running'")
        with connect(self.cfg.db) as c:
            c.execute("UPDATE download_jobs SET status='media_failed',current_stage='interrupted',error_message='Media processing interrupted; prepare again.' WHERE status='media_running'")
            c.execute("UPDATE download_jobs SET status='install_failed',current_stage='interrupted',error_message='Installation interrupted. Inspect destination for partial files before retrying.' WHERE status='install_running'")
        self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start()
    def close(self):
        self.stop.set();self.thread.join();self.pool.shutdown(wait=True)
    def loop(self):
        while not self.stop.wait(.3):
            try:
                self.active={k:v for k,v in self.active.items() if not v.done()}
                slots=self.cfg.load().concurrency-len(self.active)
                if slots<=0:continue
                with connect(self.cfg.db) as c:
                    rows=c.execute("SELECT d.job_id,j.status FROM staged_downloads d JOIN download_jobs j ON j.id=d.job_id WHERE j.status IN ('queued','media_queued','install_queued') ORDER BY j.id").fetchall()
                for row in [r for r in rows if r[0] not in self.active][:slots]:
                    jid=row[0]
                    with connect(self.cfg.db) as c:
                        kind=row[1]; target={'queued':'running','media_queued':'media_running','install_queued':'install_running'}[kind]
                        claimed=c.execute('UPDATE download_jobs SET status=?,current_stage=? WHERE id=? AND status=?',(target,target,jid,kind)).rowcount
                    if claimed:
                        self.report(jid,target)
                        self.active[jid]=self.pool.submit(self.run if kind=='queued' else self.run_media,jid, *([] if kind=='queued' else [kind]))
            except Exception:
                # Keep scheduler alive on temporary SQLite/config failures.
                self.stop.wait(2)
    def run_media(self,jid,kind):
        from .media import prepare,install
        try:
            if kind=='install_queued':install(self,jid);return
            prepare(self,jid);status='media_ready';message='Sidecars generated and validated.'
        except Exception as e:
            status='install_failed' if kind=='install_queued' else 'media_failed'
            message=str(e) if isinstance(e,DownloadError) else 'Processing interrupted or failed. Check staged files, disk space and source access.'
        with connect(self.cfg.db) as c:
            c.execute('UPDATE download_jobs SET status=?,current_stage=?,error_message=? WHERE id=?',(status,status,message if status.endswith('failed') else None,jid))
            c.execute('INSERT INTO download_history(job_id,event_type,message) VALUES (?,?,?)',(jid,status,message))
    def guard(self,jid):
        with connect(self.cfg.db) as c:s=c.execute('SELECT status FROM download_jobs WHERE id=?',(jid,)).fetchone()[0]
        if self.stop.is_set() or s not in ('running','media_running','install_running'):raise Interrupted()
    def stage(self,jid,stage):
        self.report(jid,stage)
        with connect(self.cfg.db) as c:c.execute("UPDATE download_jobs SET current_stage=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND status IN ('running','media_running','install_running')",(stage,jid))
    def report(self,jid,stage,done=None,total=None):
        with self.stage_lock:self.stage_info[jid]={"stage":stage,"done":done,"total":total}
    def progress_info(self,jid):
        with self.stage_lock:return self.stage_info.get(jid,{}).copy()
    def measured(self,jid,stage):
        self.stage(jid,stage)
        def report(n,total):
            self.guard(jid);self.report(jid,stage,n,total)
        return report
    def finish(self,jid,status,message,sha=None,path=None):
        with connect(self.cfg.db) as c:
            changed=c.execute("UPDATE download_jobs SET status=?,current_stage=?,error_message=?,progress=CASE WHEN ? IN ('staged','skipped_duplicate') THEN 100 ELSE progress END,updated_at=CURRENT_TIMESTAMP,completed_at=CURRENT_TIMESTAMP WHERE id=? AND status='running'",(status,status,message if status=='failed' else None,status,jid)).rowcount
            if changed:
                c.execute('UPDATE staged_downloads SET speed=0,sha256=?,staged_path=? WHERE job_id=?',(sha,str(path) if path else None,jid))
                c.execute('INSERT INTO download_history(job_id,event_type,message) VALUES (?,?,?)',(jid,status,message))
    def progress(self,jid,n,total,speed):
        with connect(self.cfg.db) as c:
            c.execute('UPDATE staged_downloads SET bytes_done=?,total_bytes=?,speed=? WHERE job_id=?',(n,total,speed,jid));c.execute('UPDATE download_jobs SET progress=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(min(99,n/total*100) if total else 0,jid))
    def duplicate(self,jid,h):
        with connect(self.cfg.db) as c:
            rows=c.execute("SELECT staged_path AS path FROM staged_downloads d JOIN download_jobs j ON j.id=d.job_id WHERE d.sha256=? AND d.job_id<>? AND j.status='staged' UNION SELECT local_path FROM model_files WHERE sha256=? AND download_status='installed'",(h,jid,h)).fetchall()
        for r in rows:
            try:
                p=Path(r['path']);self.guard(jid)
                if p.is_file() and digest(p)==h:return p
            except (OSError,TypeError):continue
    def run(self,jid):
        part=self.cfg.root/'downloads/temporary'/f'{jid}.part';final=part.with_suffix('.verified')
        try:
            with connect(self.cfg.db) as c:job=dict(c.execute('SELECT * FROM staged_downloads WHERE job_id=?',(jid,)).fetchone())
            for attempt in range(3):
                try:
                    self.guard(jid);url,h=self.source.resolve(job);self.guard(jid)
                    duplicate=self.duplicate(jid,h)
                    if duplicate:self.finish(jid,'skipped_duplicate','Identical verified file already exists.',h,duplicate);return
                    if final.is_file() and digest(final)==h:self.finish(jid,'staged','Recovered verified staged file.',h,final);return
                    self.transfer(jid,url,part,h)
                    self.guard(jid);self.stage(jid,'verifying')
                    if digest(part,self.measured(jid,'verifying'))!=h:
                        part.unlink();raise DownloadError('SHA256 mismatch. Partial data discarded; retry to download again.')
                    with self.finalize_lock:
                        self.guard(jid);duplicate=self.duplicate(jid,h)
                        if duplicate:
                            part.unlink();self.finish(jid,'skipped_duplicate','Identical verified file already exists.',h,duplicate);return
                        part.replace(final);self.finish(jid,'staged','Verified model staged; awaiting media and installation.',h,final);return
                except (Transient,httpx.TransportError) as e:
                    if attempt==2:raise DownloadError('Network or provider retry limit reached.') from None
                    self.stage(jid,'retry_wait');delay=e.delay if isinstance(e,Transient) else 2**(attempt+1)
                    for _ in range(delay*4):self.guard(jid);self.stop.wait(.25)
        except Interrupted:
            with connect(self.cfg.db) as c:c.execute("UPDATE download_jobs SET status='paused',current_stage='interrupted' WHERE id=? AND status='running'",(jid,));c.execute('UPDATE staged_downloads SET speed=0 WHERE job_id=?',(jid,))
        except DownloadError as e:self.finish(jid,'failed',str(e))
        except OSError:self.finish(jid,'failed','Local file operation failed. Check disk space and permissions.')
        except Exception:self.finish(jid,'failed','Unexpected download error. Retry or inspect configuration.')
    def transfer(self,jid,url,part,h):
        self.stage(jid,'downloading_model');offset=part.stat().st_size if part.exists() else 0
        if offset and digest(part)==h:return
        with self.source.stream(url,offset) as r:
            if r.status_code==416 and offset:
                part.unlink();raise Transient('Range unavailable; restarting transfer.')
            if r.headers.get('Content-Encoding','identity')!='identity' or any(x in r.headers.get('Content-Type','').lower() for x in ('text/','json','html')):raise DownloadError('Unexpected download content type or encoding.')
            length=r.headers.get('Content-Length');length=int(length) if length and length.isdigit() else None
            if r.status_code==206:
                match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',r.headers.get('Content-Range',''))
                if not match:raise DownloadError('Invalid range response.')
                start,end,total=map(int,match.groups())
                if start!=offset or end!=total-1 or end<start or (length is not None and length!=end-start+1):raise DownloadError('Unexpected range response.')
            else:offset=0;total=length
            n=offset;start_time=last=time.monotonic();self.guard(jid)
            with part.open('ab' if offset else 'wb') as f:
                for chunk in r.iter_bytes(256*1024):
                    self.guard(jid);f.write(chunk);n+=len(chunk)
                    if total is not None and n>total:raise DownloadError('Download exceeded declared size.')
                    now=time.monotonic()
                    if now-last>=.5:self.progress(jid,n,total,(n-offset)/max(.01,now-start_time));last=now
            self.progress(jid,n,total,0)
            if total is not None and n!=total:raise Transient('Incomplete response.')

class QueueRequest(BaseModel):revision:int

def install_routes(app,cfg,engine):
    @app.post('/api/jobs/enqueue')
    def enqueue(body:QueueRequest):
        with connect(cfg.db) as c:
            c.execute('BEGIN IMMEDIATE');w=c.execute('SELECT * FROM review_workspace WHERE id=1').fetchone()
            if not w['approved'] or w['revision']!=body.revision:raise HTTPException(409,'Approve the current workspace first.')
            settings=cfg.load();names={r['id']:r['name'] for r in c.execute('SELECT * FROM categories WHERE is_active=1')};batch=uuid.uuid4().hex;ids=[]
            try:
                for m in json.loads(w['payload']):
                    if not m.get('selected'):continue
                    ref=parse_ref(m['source_url'])
                    if ref.model_id!=m['id']:raise ValueError()
                    for vid,files in m['selected'].items():
                        v=next(v for v in m['versions'] if v['id']==vid)
                        for fid in files:
                            f=next(f for f in v['files'] if f['id']==fid);doc=m['documents'][vid+':'+fid];category=names[m['category_id']]
                            Sidecar.model_validate(doc['edited'])
                            if doc['path']!=destination(m,v,f,category,settings) or doc['generated']!=generate(m,v,f,category,settings):raise ValueError()
                            if not re.fullmatch(r'[a-fA-F0-9]{64}',f.get('sha256') or ''):raise ValueError()
                            existing=c.execute('SELECT job_id FROM staged_downloads WHERE revision=? AND source_model_id=? AND source_version_id=? AND source_file_id=?',(body.revision,m['id'],vid,fid)).fetchone()
                            if existing:ids.append(existing[0]);continue
                            jid=c.execute('INSERT INTO download_jobs(batch_id) VALUES (?)',(batch,)).lastrowid
                            snapshot={'file':f,'document':doc,'model_id':m['id'],'version_id':vid,'category':category,'model_name':m['name'],'version_name':v.get('name'),'source_url':ref.url,'model_type':m.get('type'),'base_model':v.get('base_model'),'preview_metadata':v.get('previews',[])}
                            c.execute('INSERT INTO staged_downloads(job_id,revision,source_model_id,source_version_id,source_file_id,filename,snapshot) VALUES (?,?,?,?,?,?,?)',(jid,body.revision,m['id'],vid,fid,f['name'],json.dumps(snapshot)));ids.append(jid)
                            c.execute('INSERT INTO download_history(job_id,event_type,message) VALUES (?,?,?)',(jid,'queued','Approved file queued for staging.'))
                if not ids:raise ValueError()
            except (KeyError,TypeError,ValueError,StopIteration):raise HTTPException(422,'Selected files require current approved metadata, supported source and SHA256. Refresh source metadata if needed.') from None
            return {'job_ids':ids}
    @app.post('/api/jobs/{jid}/{action}')
    def action(jid:int,action:str):
        transitions={'pause':({'queued','running'},'paused'),'resume':({'paused'},'queued'),'retry':({'failed'},'queued'),'cancel':({'queued','running','paused','failed'},'cancelled')}
        if action not in transitions:raise HTTPException(400,'Unknown action.')
        states,target=transitions[action]
        with connect(cfg.db) as c:
            c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT j.status FROM download_jobs j JOIN staged_downloads d ON d.job_id=j.id WHERE j.id=?',(jid,)).fetchone()
            if not r:raise HTTPException(404,'Job not found.')
            if r[0] not in states:raise HTTPException(409,'Action unavailable for current status.')
            if action in ('resume','retry') and jid in engine.active and not engine.active[jid].done():raise HTTPException(409,'Worker is stopping; retry in a moment.')
            c.execute('UPDATE download_jobs SET status=?,current_stage=?,error_message=NULL,updated_at=CURRENT_TIMESTAMP,completed_at=NULL WHERE id=?',(target,target,jid));c.execute('UPDATE staged_downloads SET speed=0 WHERE job_id=?',(jid,));c.execute('INSERT INTO download_history(job_id,event_type,message) VALUES (?,?,?)',(jid,target,'User action: '+action))
        return {'status':target}
    @app.get('/api/history')
    def history():
        with connect(cfg.db) as c:return [dict(r) for r in c.execute('SELECT * FROM download_history ORDER BY id DESC LIMIT 500')]
