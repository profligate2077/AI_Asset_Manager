import os
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from .config import Config,Settings
from .db import connect,migrate
from .provider import validate_batch,parse_ref,CivitaiProvider,get_token
from pydantic import BaseModel, Field

class ImportInput(BaseModel):
    text: str = Field(max_length=100000)

class CollectionLinksInput(BaseModel):
    collection_url: str = Field(max_length=2048)
    text: str = Field(max_length=100000)

class CollectionHTMLInput(BaseModel):
    collection_url: str = Field(max_length=2048)
    text: str = Field(max_length=8000000)

class CredentialInput(BaseModel):
    token: str = Field(max_length=4096)

def create_app(data_dir=None, download_source=None):
    cfg=Config(data_dir or os.getenv('CAM_DATA_DIR') or Path(__file__).resolve().parents[1]/'data')
    from .downloads import Engine, install_routes as download_routes
    engine=Engine(cfg,download_source)
    @asynccontextmanager
    async def lifespan(app):
        migrate(cfg.db); engine.start()
        try: yield
        finally: engine.close()
    app=FastAPI(title='AI Asset Manager',version='0.7.0',lifespan=lifespan)
    @app.exception_handler(RequestValidationError)
    async def safe_validation(request, exc):
        return JSONResponse({'detail':'Invalid request fields.'},status_code=422)
    static=Path(__file__).parent/'static'
    @app.middleware('http')
    async def local_only(request:Request,call_next):
        if request.url.hostname not in ('127.0.0.1','localhost','::1','testserver'):
            return JSONResponse({'detail':'Invalid host'},status_code=403)
        if request.method not in ('GET','HEAD','OPTIONS'):
            origin=request.headers.get('origin')
            if origin and origin != f'{request.url.scheme}://{request.url.netloc}': return JSONResponse({'detail':'Invalid origin'},status_code=403)
        return await call_next(request)
    @app.get('/')
    def home(): return FileResponse(static/'index.html')
    @app.get('/api/settings')
    def settings(): return cfg.load()
    @app.put('/api/settings')
    def save_settings(s:Settings): cfg.save(s); return s
    @app.get('/api/paths')
    def paths(): return cfg.validate_paths()
    @app.get('/api/categories')
    def categories():
        with connect(cfg.db) as c: return [dict(r) for r in c.execute('SELECT * FROM categories ORDER BY sort_order')]
    @app.get('/api/dashboard')
    def dashboard():
        with connect(cfg.db) as c:
            result={k:c.execute(q).fetchone()[0] for k,q in {'models':"SELECT count(*) FROM models WHERE library_status='installed'",'versions':"SELECT count(DISTINCT version_id) FROM model_files WHERE download_status='installed'",'files':"SELECT count(*) FROM model_files WHERE download_status='installed'",'storage':"SELECT coalesce(sum(file_size),0) FROM model_files WHERE download_status='installed'",'pending':"SELECT count(*) FROM download_jobs WHERE status='queued'",'failed':"SELECT count(*) FROM download_jobs WHERE status='failed'"}.items()}
            result['activity']=[dict(r) for r in c.execute('SELECT * FROM download_history ORDER BY id DESC LIMIT 10')]
            return result
    @app.get('/api/library')
    def library(q:str=''):
        with connect(cfg.db) as c: return [dict(r) for r in c.execute('SELECT m.*,c.name AS category FROM models m LEFT JOIN categories c ON m.category_id=c.id WHERE m.name LIKE ? ORDER BY m.name LIMIT 200',('%'+q+'%',))]
    @app.get('/api/jobs')
    def jobs():
        with connect(cfg.db) as c: rows=[dict(r) for r in c.execute('SELECT j.*,d.filename,d.bytes_done,d.total_bytes,d.speed,d.sha256,d.staged_path,json_extract(d.snapshot,"$.document.path") AS destination FROM download_jobs j LEFT JOIN staged_downloads d ON d.job_id=j.id ORDER BY j.id DESC LIMIT 200')]
        for row in rows:
            if row['status'] in ('running','media_running','install_running'):row['stage_progress']=engine.progress_info(row['id'])
        return rows
    @app.post('/api/import/collection')
    def get_collection(body:ImportInput):
        from .collections import collection_info
        try: return collection_info(body.text,token=get_token())
        except ValueError as e: raise HTTPException(400,str(e))
    @app.post('/api/import/collection-html')
    def get_collection_html(body:CollectionHTMLInput):
        from .collections import html_members
        try: return html_members(body.collection_url,body.text)
        except ValueError as e: raise HTTPException(400,str(e))
    @app.post('/api/import/collection-links')
    def get_collection_links(body:CollectionLinksInput):
        from .collections import member_links
        try: return member_links(body.collection_url,body.text)
        except ValueError as e: raise HTTPException(400,str(e))
    @app.post('/api/import/validate')
    def validate_import(body:ImportInput):
        try: return validate_batch(body.text)
        except ValueError as e: raise HTTPException(400,str(e))
    @app.post('/api/import/retrieve')
    def retrieve_import(body:ImportInput):
        # One request at a time from the UI; never follow redirects or switch domains.
        try:
            ref=parse_ref(body.text)
            return CivitaiProvider(get_token()).fetch(ref)
        except ValueError as e: raise HTTPException(400,str(e) if str(e) in ('Unsupported provider host.','Rate limited. Retry later.','Access denied. Check your API credential and permissions.','Provider network request failed.','Unexpected provider response.') or str(e).startswith('Provider returned HTTP ') else 'Invalid URL or unexpected provider response.')
    @app.post('/api/credentials/test')
    def test_credential(body:ImportInput):
        if not get_token(): raise HTTPException(400,'No API credential configured.')
        result=retrieve_import(body)
        return {'name':result['name'],'source_url':result['source_url'],'versions':len(result['versions'])}
    @app.get('/api/credentials')
    def credential_status(): return {'configured':bool(get_token()),'windows_vault':os.name=='nt'}
    @app.put('/api/credentials')
    def save_credential(body:CredentialInput):
        if os.name!='nt': raise HTTPException(400,'Windows Credential Manager is unavailable. Use CAM_CIVITAI_TOKEN for local testing.')
        try:
            from keyring.backends.Windows import WinVaultKeyring
            vault=WinVaultKeyring()
            if body.token.strip(): vault.set_password('AI Asset Manager','civitai.com',body.token.strip())
            elif vault.get_password('AI Asset Manager','civitai.com'): vault.delete_password('AI Asset Manager','civitai.com')
        except Exception: raise HTTPException(500,'Credential Manager operation failed.') from None
        return {'configured':bool(get_token())}
    from .review import install_routes
    install_routes(app,cfg)
    download_routes(app,cfg,engine)
    from .media import routes as media_routes
    media_routes(app,cfg,engine)
    from .library import routes as library_routes
    library_routes(app,cfg,engine)
    from .maintenance import routes as maintenance_routes
    maintenance_routes(app,cfg,engine)
    app.mount('/static',StaticFiles(directory=static),name='static')
    return app
