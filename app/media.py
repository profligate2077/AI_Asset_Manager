"""Phase five: verified staging, bounded image retrieval and explicit installation."""
import json, os, shutil, warnings, hashlib, time
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from PIL import Image, ImageOps
from fastapi import HTTPException
from pydantic import BaseModel
from .db import connect
from .downloads import digest, DownloadError, Interrupted
from .provider import parse_ref
from .review import Sidecar, model_type

MAX_IMAGE=25*1024*1024
MAX_FRAMES=50

def image_allowed(url):
    try:
        p=urlsplit(url)
        return p.scheme=='https' and p.hostname in ('image.civitai.com','image.civitai.red','imagecache.civitai.com','blobs-b2.civitai.com') and not p.username and not p.password and p.port in (None,443)
    except ValueError:return False

def encode(paths, output, settings, report=None):
    frames=[]
    if not paths or len(paths)>MAX_FRAMES:raise DownloadError('Select 1–50 preview images.')
    if len(paths)*settings.webp_width*settings.webp_height>50_000_000:raise DownloadError('Animation exceeds processing pixel budget.')
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        for index,path in enumerate(paths):
            with Image.open(path) as im:
                if im.width*im.height>40_000_000:raise DownloadError('Preview exceeds pixel limit.')
                frames.append(ImageOps.fit(ImageOps.exif_transpose(im).convert('RGB'),(settings.webp_width,settings.webp_height),method=Image.Resampling.LANCZOS))
            if report:report('resizing_images',index+1,len(paths))
    tmp=output.with_suffix('.tmp')
    if report:report('encoding_webp')
    frames[0].save(tmp,format='WEBP',save_all=True,append_images=frames[1:],quality=settings.webp_quality,lossless=False,duration=settings.frame_duration,loop=settings.webp_loop)
    with Image.open(tmp) as im:
        if im.format!='WEBP' or im.size!=(settings.webp_width,settings.webp_height):raise DownloadError('WebP validation failed.')
        count=im.n_frames
        for i in range(count):
            im.seek(i);im.load()
            if report:report('validating_webp',i+1,count)
    tmp.replace(output)
    return count

def read_job(cfg,jid):
    with connect(cfg.db) as c:
        r=c.execute('SELECT d.*,j.status FROM staged_downloads d JOIN download_jobs j ON j.id=d.job_id WHERE d.job_id=?',(jid,)).fetchone()
        if not r:raise DownloadError('Job not found.')
        return dict(r)

def folder(cfg,jid):
    p=cfg.root/'downloads/temporary'/f'media-{jid}';p.mkdir(exist_ok=True);return p

def verified(cfg,j,report=None,check_hash=True):
    p=Path(j['staged_path'] or '').resolve();root=(cfg.root/'downloads/temporary').resolve()
    if not p.is_relative_to(root) or p.suffix!='.verified' or not p.is_file() or (check_hash and digest(p,report)!=j['sha256']):raise DownloadError('Verified staged model is missing or changed.')
    return p

def previews(source,j):
    snap=json.loads(j['snapshot']);ref=parse_ref(snap['source_url']);url='https://'+ref.host+'/api/v1/models/'+ref.model_id
    with source.client() as c:
        r=c.get(url,headers=source.headers(url));source.check(r);m=r.json()
    if str(m.get('id'))!=j['source_model_id']:raise DownloadError('Source model mismatch.')
    v=next((v for v in m['modelVersions'] if str(v['id'])==j['source_version_id']),None)
    if v is None:raise DownloadError('Source version unavailable.')
    return [im['url'] for im in v.get('images',[]) if im.get('type','image')=='image' and im.get('url')]

def fetch_image(source,url,path):
    with source.client() as c:
        for _ in range(5):
            if not image_allowed(url):
                try:
                    host=urlsplit(url).hostname or ''
                except ValueError:
                    host=''
                # Report only a DNS-like hostname, never URL paths, query strings or credentials.
                import re
                host=host if re.fullmatch(r'[a-zA-Z0-9.-]{1,253}',host) else 'invalid or missing hostname'
                raise DownloadError(f'Unrecognized or unsafe preview host: {host}; request blocked.')
            with c.stream('GET',url,headers={'Accept':'image/*'}) as r:
                if r.is_redirect:url=urljoin(url,r.headers.get('Location',''));continue
                source.check(r)
                if r.status_code!=200:raise DownloadError('Incomplete preview response.')
                total=0;tmp=path.with_suffix('.part')
                with tmp.open('wb') as f:
                    for chunk in r.iter_bytes():
                        total+=len(chunk)
                        if total>MAX_IMAGE:raise DownloadError('Preview exceeds size limit.')
                        f.write(chunk)
                with Image.open(tmp) as im:
                    if im.width*im.height>40_000_000:raise DownloadError('Preview exceeds pixel limit.')
                    im.verify()
                tmp.replace(path);return
    raise DownloadError('Too many preview redirects.')

def prepare(engine,jid):
    cfg=engine.cfg;j=read_job(cfg,jid);verified(cfg,j,engine.measured(jid,'verifying_staged'));snap=json.loads(j['snapshot']);p=folder(cfg,jid)
    engine.stage(jid,'downloading_previews');urls=previews(engine.source,j)
    if not urls or len(urls)>MAX_FRAMES:raise DownloadError('Version has no images or exceeds 50-image limit.')
    # Cache only when the exact source gallery matches; do not persist signed URLs.
    import hashlib
    signature=hashlib.sha256(json.dumps(urls).encode()).hexdigest();marker=p/'gallery.sha256'
    if not marker.exists() or marker.read_text()!=signature:
        for old in p.glob('image-*'):old.unlink()
        marker.write_text(signature)
    paths=[]
    engine.report(jid,'downloading_previews',0,len(urls))
    for i,url in enumerate(urls):
        engine.guard(jid);path=p/f'image-{i}.bin'
        if not path.exists():fetch_image(engine.source,url,path)
        paths.append(path);engine.report(jid,'downloading_previews',i+1,len(urls))
    engine.guard(jid);engine.stage(jid,'processing_previews');s=cfg.load();count=encode(paths,p/'preview.webp',s,lambda stage,done=None,total=None: (engine.guard(jid),engine.report(jid,stage,done,total)))
    engine.stage(jid,'writing_sidecars')
    doc=Sidecar.model_validate(snap['document']['edited']).model_dump(by_alias=True)
    (p/'metadata.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf-8')
    (p/'manifest.json').write_text(json.dumps({'frames':count,'width':s.webp_width,'height':s.webp_height,'webp_hash':digest(p/'preview.webp'),'json_hash':digest(p/'metadata.json')}))
    engine.guard(jid)


def target(cfg,j):
    snap=json.loads(j['snapshot']);root=Path(cfg.load().model_root)
    if not root.is_absolute() or not root.is_dir():raise DownloadError('Configured model root must exist.')
    root=root.resolve();p=Path(snap['document']['path'])
    if not p.is_absolute() or not p.resolve().is_relative_to(root) or p.resolve()==root:raise DownloadError('Approved destination no longer matches model root.')
    if p.suffix.lower() in ('','.json','.webp'):raise DownloadError('Invalid model extension.')
    return p.resolve()

def install(engine,jid):
    cfg=engine.cfg;j=read_job(cfg,jid);src=verified(cfg,j,check_hash=False);snap=json.loads(j['snapshot']);p=folder(cfg,jid);dest=target(cfg,j)
    manifest=json.loads((p/'manifest.json').read_text());meta=p/'metadata.json';webp=p/'preview.webp'
    if digest(meta)!=manifest['json_hash'] or digest(webp)!=manifest['webp_hash']:raise DownloadError('Staged sidecars changed. Prepare again.')
    Sidecar.model_validate_json(meta.read_text(encoding='utf-8'))
    outputs=[(src,dest,j['sha256']),(meta,dest.with_suffix('.json'),manifest['json_hash']),(webp,dest.with_suffix('.webp'),manifest['webp_hash'])]
    created=[];engine.stage(jid,'waiting_to_install')
    with engine.finalize_lock:
        engine.guard(jid)
        if any(d.exists() or d.is_symlink() for _,d,_ in outputs):raise DownloadError('Destination collision. Existing files were not changed.')
        with connect(cfg.db) as c:
            if c.execute("SELECT 1 FROM model_files WHERE sha256=? AND download_status='installed'",(j['sha256'],)).fetchone():raise DownloadError('Hash already registered as installed; inspect library.')
        try:
            dest.parent.mkdir(parents=True,exist_ok=True)
            # Exclusive creation prevents overwrites; sidecars first, model last.
            for source,out,h in outputs[1:]+outputs[:1]:
                engine.guard(jid)
                is_model=source==src
                stage='copying_model' if is_model else 'installing_sidecars'
                report=engine.measured(jid,stage);total=source.stat().st_size;n=0;last=0;hasher=hashlib.sha256()
                with source.open('rb') as f,out.open('xb') as g:
                    created.append(out)
                    for chunk in iter(lambda:f.read(4*1024*1024),b''):
                        g.write(chunk);hasher.update(chunk);n+=len(chunk)
                        if time.monotonic()-last>=.5 or n==total:report(n,total);last=time.monotonic()
                    if hasher.hexdigest()!=h:raise DownloadError('Staged file changed during installation.')
                    engine.stage(jid,'flushing_model' if is_model else 'flushing_sidecars');g.flush();os.fsync(g.fileno())
                if digest(out,engine.measured(jid,'verifying_installation' if is_model else 'verifying_sidecars'))!=h:raise DownloadError('Installed file verification failed.')
            engine.stage(jid,'registering')
            with connect(cfg.db) as c:
                cat=c.execute('SELECT id FROM categories WHERE name=?',(snap['category'],)).fetchone()
                c.execute("INSERT INTO models(source,source_model_id,name,model_type,category_id,source_url,library_status) VALUES ('civitai',?,?,?,?,?,'installed') ON CONFLICT(source,source_model_id) DO UPDATE SET library_status='installed'",(j['source_model_id'],snap['model_name'],model_type(snap['model_type']),cat[0] if cat else None,snap['source_url']))
                mid=c.execute("SELECT id FROM models WHERE source='civitai' AND source_model_id=?",(j['source_model_id'],)).fetchone()[0]
                c.execute("INSERT INTO model_versions(model_id,source_version_id,version_name,base_model,download_status) VALUES (?,?,?,?,'installed') ON CONFLICT(model_id,source_version_id) DO UPDATE SET download_status='installed'",(mid,j['source_version_id'],snap['version_name'],snap['base_model']))
                vid=c.execute('SELECT id FROM model_versions WHERE model_id=? AND source_version_id=?',(mid,j['source_version_id'])).fetchone()[0]
                fid=c.execute("INSERT INTO model_files(version_id,source_file_id,filename,local_path,file_format,file_size,sha256,is_primary,precision,download_status,installed_at) VALUES (?,?,?,?,?,?,?,?,?,'installed',CURRENT_TIMESTAMP)",(vid,j['source_file_id'],dest.name,str(dest),snap['file'].get('format'),dest.stat().st_size,j['sha256'],int(bool(snap['file'].get('primary'))),snap['file'].get('precision'))).lastrowid
                c.execute('INSERT INTO model_metadata(model_file_id,metadata_json,generated_metadata_json,is_approved,approved_at) VALUES (?,?,?,1,CURRENT_TIMESTAMP)',(fid,meta.read_text(encoding='utf-8'),json.dumps(snap['document']['generated'])))
                c.execute("UPDATE download_jobs SET status='completed',current_stage='completed',model_id=?,version_id=?,progress=100,completed_at=CURRENT_TIMESTAMP WHERE id=?",(mid,vid,jid))
                c.execute('UPDATE staged_downloads SET staged_path=? WHERE job_id=?',(str(dest),jid))
                c.execute("INSERT INTO download_history(job_id,event_type,message) VALUES (?,'completed','Verified asset installed and registered.')",(jid,))
        except BaseException:
            for out in reversed(created):out.unlink(missing_ok=True)
            raise
    # Keep shared verified files if another job references them.
    with connect(cfg.db) as c:
        shared=c.execute('SELECT 1 FROM staged_downloads WHERE job_id<>? AND staged_path=?',(jid,str(src))).fetchone()
    if not shared:
        try:src.unlink(missing_ok=True)
        except OSError:pass
    shutil.rmtree(p,ignore_errors=True)

class InstallConsent(BaseModel):
    confirmed:bool=False

def routes(app,cfg,engine):
    @app.post('/api/media/{jid}/prepare')
    def queue_media(jid:int):
        with connect(cfg.db) as c:
            n=c.execute("UPDATE download_jobs SET status='media_queued',current_stage='media_queued',error_message=NULL WHERE id=? AND status IN ('staged','media_failed','media_ready','install_failed')",(jid,)).rowcount
            if not n:raise HTTPException(409,'Job not available for preview processing.')
        return {'status':'media_queued'}
    @app.get('/api/media/{jid}/preview')
    def preview(jid:int):
        from fastapi.responses import FileResponse
        j=read_job(cfg,jid);p=folder(cfg,jid)/'preview.webp'
        if j['status'] not in ('media_ready','install_failed') or not p.is_file():raise HTTPException(404,'Preview not ready.')
        return FileResponse(p,media_type='image/webp')
    @app.post('/api/media/{jid}/install')
    def queue_install(jid:int,body:InstallConsent):
        if not body.confirmed:raise HTTPException(400,'Explicit compatibility confirmation required.')
        with connect(cfg.db) as c:
            n=c.execute("UPDATE download_jobs SET status='install_queued',current_stage='install_queued',error_message=NULL WHERE id=? AND status IN ('media_ready','install_failed')",(jid,)).rowcount
            if not n:raise HTTPException(409,'Prepare sidecars first.')
        return {'status':'install_queued'}
