"""Local catalog operations. All filesystem access is constrained to the configured root."""
import csv, io, json, os, tempfile, shutil, uuid
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from .db import connect
from .review import Sidecar
from .downloads import digest

EXTENSIONS={'.safetensors','.ckpt','.pt','.pth','.bin','.gguf'}

def safe_path(cfg,value):
    root=Path(cfg.load().model_root)
    p=Path(value or '')
    if not root.is_absolute() or not p.is_absolute() or not p.resolve().is_relative_to(root.resolve()):
        raise HTTPException(400,'File is outside the configured model root.')
    return p

def records(cfg):
    with connect(cfg.db) as c:
        rows=[dict(r) for r in c.execute('''SELECT f.id,f.filename,f.local_path,f.file_size,f.sha256,f.installed_at,m.id AS model_id,m.name,m.creator,m.model_type,m.source_url,coalesce(c.name,'Uncategorized') AS category,v.id AS version_id,v.version_name,v.base_model,md.metadata_json, (SELECT group_concat(t.name, ', ') FROM tags t JOIN model_tags mt ON t.id=mt.tag_id WHERE mt.model_id=m.id) AS tags FROM model_files f JOIN model_versions v ON f.version_id=v.id JOIN models m ON v.model_id=m.id LEFT JOIN categories c ON m.category_id=c.id LEFT JOIN model_metadata md ON md.model_file_id=f.id WHERE f.download_status='installed' ORDER BY f.id DESC''')]
    for r in rows:
        try:
            p=safe_path(cfg,r['local_path']); r['exists']=p.is_file(); r['json_exists']=safe_path(cfg,p.with_suffix('.json')).is_file(); r['webp_exists']=safe_path(cfg,p.with_suffix('.webp')).is_file()
        except (HTTPException,OSError):
            r.update(exists=False,json_exists=False,webp_exists=False)
        try: r['metadata']=json.loads(r.pop('metadata_json') or '{}')
        except ValueError: r['metadata']={}
        if not isinstance(r['metadata'],dict): r['metadata']={}
        # Older installations stored creator and tags in the generated description.
        for line in str(r['metadata'].get('description','')).splitlines():
            key,sep,val=line.partition(': ')
            if sep and key=='Artist' and not r['creator']: r['creator']=val
            if sep and key=='Tags' and not r['tags']: r['tags']=val
    return rows

def get_file(cfg,fid):
    with connect(cfg.db) as c:
        r=c.execute("SELECT * FROM model_files WHERE id=? AND download_status='installed'",(fid,)).fetchone()
    if not r: raise HTTPException(404,'Installed file not found.')
    return safe_path(cfg,r['local_path']),dict(r)

class Register(BaseModel):
    path:str

class Edit(BaseModel):
    metadata:Sidecar


class DeleteConsent(BaseModel):
    confirmed:bool=False


def routes(app,cfg,engine):
    @app.post('/api/catalog/{fid}/delete')
    def delete(fid:int,body:DeleteConsent):
        if not body.confirmed:raise HTTPException(400,'Explicit deletion confirmation required.')
        # Serialize with installation. Recoverable removal, never recursively delete folders.
        with engine.finalize_lock:
            p,r=get_file(cfg,fid)
            if not Path(cfg.load().model_root).is_dir():raise HTTPException(409,'Forge model root unavailable; removal blocked.')
            if p.suffix.lower() not in EXTENSIONS:raise HTTPException(400,'Unsupported model extension.')
            paths=[p,p.with_suffix('.json'),p.with_suffix('.webp')]
            for path in paths:
                safe_path(cfg,path)
                if path.is_symlink() or (path.exists() and not path.is_file()):raise HTTPException(409,'Unsafe asset path; removal blocked.')
            trash=cfg.root/'trash'/f'{fid}-{uuid.uuid4().hex}'
            if trash.resolve().is_relative_to(Path(cfg.load().model_root).resolve()):raise HTTPException(409,'Recovery folder must be outside Forge model root.')
            # An unmanaged file with the same stem may also use these sidecars.
            if p.parent.is_dir() and any(q.suffix.lower() in EXTENSIONS and q.stem.casefold()==p.stem.casefold() and q!=p for q in p.parent.iterdir()):raise HTTPException(409,'Another model shares this basename; removal blocked.')
            moved=[]
            try:
                with connect(cfg.db) as c:
                    c.execute('BEGIN IMMEDIATE')
                    others=c.execute("SELECT local_path FROM model_files WHERE id<>? AND download_status='installed'",(fid,)).fetchall()
                    targets={os.path.normcase(str(x.resolve())) for x in paths}
                    for other in others:
                        if not other[0]:continue
                        q=Path(other[0]);other_paths=[q,q.with_suffix('.json'),q.with_suffix('.webp')]
                        if targets.intersection(os.path.normcase(str(x.resolve())) for x in other_paths):raise HTTPException(409,'Another catalog file shares these assets; removal blocked.')
                    trash.mkdir(parents=True,exist_ok=False)
                    (trash/'assets').mkdir()
                    (trash/'manifest.json').write_text(json.dumps({'record':r,'original_paths':[str(x) for x in paths]},indent=2),encoding='utf-8')
                    for path in paths:
                        if path.exists():
                            dest=trash/'assets'/path.name
                            # Same-volume rename is fast; cross-volume move copies before removing source.
                            shutil.move(str(path),str(dest));moved.append((path,dest))
                    c.execute('DELETE FROM model_metadata WHERE model_file_id=?',(fid,))
                    c.execute('DELETE FROM model_files WHERE id=?',(fid,))
                    c.execute("UPDATE model_versions SET download_status='removed' WHERE id=? AND NOT EXISTS (SELECT 1 FROM model_files WHERE version_id=? AND download_status='installed')",(r['version_id'],r['version_id']))
                    c.execute("UPDATE models SET library_status='removed' WHERE id=(SELECT model_id FROM model_versions WHERE id=?) AND NOT EXISTS (SELECT 1 FROM model_versions v JOIN model_files f ON f.version_id=v.id WHERE v.model_id=models.id AND f.download_status='installed')",(r['version_id'],))
            except Exception as e:
                for original,dest in reversed(moved):
                    if dest.exists() and not original.exists():shutil.move(str(dest),str(original))
                if isinstance(e,HTTPException):raise
                raise HTTPException(409,'Removal failed. Check permissions, open files and the recovery folder.') from None
            return {'ok':True,'recovery_folder':str(trash)}

    @app.get('/api/catalog')
    def catalog(): return records(cfg)
    @app.get('/api/catalog/{fid}/preview')
    def preview(fid:int):
        p,_=get_file(cfg,fid); p=safe_path(cfg,p.with_suffix('.webp'))
        if not p.is_file(): raise HTTPException(404,'Preview missing.')
        return FileResponse(p,media_type='image/webp',headers={'Cache-Control':'no-cache'})
    @app.post('/api/catalog/{fid}/open')
    def open_folder(fid:int):
        p,_=get_file(cfg,fid)
        if not p.parent.is_dir(): raise HTTPException(404,'Folder missing.')
        if os.name!='nt': raise HTTPException(400,'Explorer is only available on Windows.')
        os.startfile(str(p.parent)); return {'ok':True}
    @app.post('/api/catalog/{fid}/verify')
    def verify(fid:int):
        p,r=get_file(cfg,fid)
        if not p.is_file(): raise HTTPException(404,'Model file missing.')
        h=digest(p); return {'sha256':h,'matches':h==r['sha256'] if r['sha256'] else None}
    @app.put('/api/catalog/{fid}/metadata')
    def edit(fid:int,body:Edit):
        p,_=get_file(cfg,fid)
        if not p.is_file(): raise HTTPException(404,'Model file missing.')
        target=safe_path(cfg,p.with_suffix('.json')); value=body.metadata.model_dump_json(indent=4,by_alias=True)
        old=target.read_bytes() if target.exists() else None
        def write(data):
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f: f.write(data); tmp=Path(f.name)
            try: os.replace(tmp,target)
            finally: tmp.unlink(missing_ok=True)
        if old is not None:
            with tempfile.NamedTemporaryFile(dir=cfg.root/'backups',prefix=f'metadata-{fid}-',suffix='.json',delete=False) as f: f.write(old)
        write(value.encode('utf-8'))
        try:
            with connect(cfg.db) as c:
                c.execute('INSERT INTO model_metadata(model_file_id,metadata_json,is_approved) VALUES (?,?,1) ON CONFLICT(model_file_id) DO UPDATE SET metadata_json=excluded.metadata_json,updated_at=CURRENT_TIMESTAMP',(fid,value))
        except Exception:
            if old is None: target.unlink(missing_ok=True)
            else: write(old)
            raise
        return {'ok':True}
    @app.get('/api/maintenance/scan')
    def scan():
        root=Path(cfg.load().model_root)
        if not root.is_absolute() or not root.is_dir(): raise HTTPException(400,'Model root unavailable.')
        managed=records(cfg); known={os.path.normcase(str(Path(r['local_path']).resolve())) for r in managed if r['local_path']}
        unknown=[]
        for directory,dirs,files in os.walk(root,followlinks=False):
            dirs[:]=[d for d in dirs if not Path(directory,d).is_symlink()]
            for name in files:
                p=Path(directory,name)
                if p.suffix.lower() not in EXTENSIONS: continue
                try: safe_path(cfg,p)
                except HTTPException: continue
                if os.path.normcase(str(p.resolve())) not in known: unknown.append(str(p))
        return {'unregistered':sorted(unknown),'missing':[r for r in managed if not r['exists'] or not r['json_exists'] or not r['webp_exists']]}
    @app.post('/api/maintenance/register')
    def register(body:Register):
        p=safe_path(cfg,body.path).resolve()
        if not p.is_file() or p.suffix.lower() not in EXTENSIONS: raise HTTPException(400,'Unsupported or missing model file.')
        h=digest(p); size=p.stat().st_size; s=cfg.load(); rel=p.relative_to(Path(s.model_root).resolve()); typ=next((k for k,v in s.mappings.items() if v.casefold()==rel.parts[0].casefold()),'Uncategorized')
        with connect(cfg.db) as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM model_files WHERE local_path=? OR sha256=?',(str(p),h)).fetchone(): raise HTTPException(409,'File path or content already registered.')
            mid=c.execute("INSERT INTO models(source,source_model_id,name,model_type,category_id,library_status) VALUES ('local',?,?,?,(SELECT id FROM categories WHERE name='Uncategorized'),'installed') ON CONFLICT(source,source_model_id) DO UPDATE SET library_status='installed'",(h,p.stem,typ));mid=c.execute("SELECT id FROM models WHERE source='local' AND source_model_id=?",(h,)).fetchone()[0]
            vid=c.execute("INSERT INTO model_versions(model_id,source_version_id,version_name,download_status) VALUES (?,'local','Local file','installed') ON CONFLICT(model_id,source_version_id) DO UPDATE SET download_status='installed'",(mid,));vid=c.execute("SELECT id FROM model_versions WHERE model_id=? AND source_version_id='local'",(mid,)).fetchone()[0]
            fid=c.execute("INSERT INTO model_files(version_id,source_file_id,filename,local_path,file_size,sha256,download_status,installed_at) VALUES (?,'local',?,?,?,?,'installed',CURRENT_TIMESTAMP)",(vid,p.name,str(p),size,h)).lastrowid
            side=safe_path(cfg,p.with_suffix('.json'))
            if side.is_file():
                try: value=Sidecar.model_validate_json(side.read_text(encoding='utf-8')).model_dump_json(by_alias=True); c.execute('INSERT INTO model_metadata(model_file_id,metadata_json) VALUES (?,?)',(fid,value))
                except (ValueError,OSError): pass
        return {'id':fid}
    @app.get('/api/maintenance/export')
    def export(format:str='json'):
        rows=records(cfg)
        if format=='json': return Response(json.dumps(rows,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename=catalog.json'})
        if format!='csv': raise HTTPException(400,'Unknown export format.')
        out=io.StringIO(); fields=['name','creator','model_type','category','version_name','base_model','filename','local_path','sha256','file_size','exists','json_exists','webp_exists']; w=csv.DictWriter(out,fieldnames=fields,extrasaction='ignore');w.writeheader()
        for row in rows: w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v) for k,v in row.items()})
        return Response(out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=catalog.csv'})
