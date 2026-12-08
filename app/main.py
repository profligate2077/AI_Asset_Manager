import os
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .config import Config,Settings
from .db import connect,migrate

def create_app(data_dir=None):
    cfg=Config(data_dir or os.getenv('CAM_DATA_DIR') or Path(__file__).resolve().parents[1]/'data')
    @asynccontextmanager
    async def lifespan(app):
        migrate(cfg.db); yield
    app=FastAPI(title='AI Asset Manager',version='0.1.0',lifespan=lifespan)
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
            result={k:c.execute(q).fetchone()[0] for k,q in {'models':'SELECT count(*) FROM models','versions':"SELECT count(DISTINCT version_id) FROM model_files WHERE download_status='installed'",'files':"SELECT count(*) FROM model_files WHERE download_status='installed'",'storage':"SELECT coalesce(sum(file_size),0) FROM model_files WHERE download_status='installed'",'pending':"SELECT count(*) FROM download_jobs WHERE status='queued'",'failed':"SELECT count(*) FROM download_jobs WHERE status='failed'"}.items()}
            result['activity']=[dict(r) for r in c.execute('SELECT * FROM download_history ORDER BY id DESC LIMIT 10')]
            return result
    @app.get('/api/library')
    def library(q:str=''):
        with connect(cfg.db) as c: return [dict(r) for r in c.execute('SELECT m.*,c.name AS category FROM models m LEFT JOIN categories c ON m.category_id=c.id WHERE m.name LIKE ? ORDER BY m.name LIMIT 200',('%'+q+'%',))]
    @app.get('/api/jobs')
    def jobs():
        with connect(cfg.db) as c: return [dict(r) for r in c.execute('SELECT * FROM download_jobs ORDER BY id DESC LIMIT 200')]
    app.mount('/static',StaticFiles(directory=static),name='static')
    return app
