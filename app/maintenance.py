"""Catalog-only backups and explicitly offline restoration."""
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing
from fastapi import HTTPException
from .db import connect


def validate_database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as c:
        if c.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Database integrity check failed.')
        if c.execute('PRAGMA user_version').fetchone()[0] != 3:
            raise ValueError('Expected catalog schema v3.')
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'models','model_files','model_versions','download_jobs','staged_downloads','review_workspace','model_metadata','categories'} <= tables:
            raise ValueError('Not an Asset Manager catalog.')
        if c.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Database foreign key check failed.')


def backup(cfg):
    if not cfg.db.is_file():raise ValueError('Live catalog does not exist.')
    path=cfg.root/'backups'/f'catalog-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}.db'
    try:
        with closing(sqlite3.connect(cfg.db.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(path)) as dst:
            src.backup(dst)
        validate_database(path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def restore_offline(cfg, source):
    source=Path(source).resolve()
    if source==cfg.db.resolve():raise ValueError('Choose a backup, not the live catalog.')
    validate_database(source)
    if any(Path(str(cfg.db)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
        raise ValueError('Database journal exists. Stop the application cleanly before restoring.')
    safety=backup(cfg)
    # SQLite backup API copies consistent pages and uses a destination transaction.
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(cfg.db)) as dst:
        src.backup(dst)
    validate_database(cfg.db)
    return safety


def routes(app,cfg,engine):
    @app.post('/api/maintenance/backup')
    def create_backup():
        try:
            p=backup(cfg)
            return {'path':str(p),'size':p.stat().st_size}
        except (OSError,sqlite3.Error,ValueError):
            raise HTTPException(500,'Catalog backup failed. Check database integrity and disk permissions.') from None

    @app.get('/api/maintenance/backups')
    def list_backups():
        return [{'name':p.name,'size':p.stat().st_size} for p in sorted((cfg.root/'backups').glob('catalog-*.db'),reverse=True) if p.is_file()]

    @app.post('/api/maintenance/prepare-all')
    def prepare_all():
        with connect(cfg.db) as c:
            n=c.execute("UPDATE download_jobs SET status='media_queued',current_stage='media_queued',error_message=NULL WHERE status='staged' AND id IN (SELECT job_id FROM staged_downloads)").rowcount
        return {'queued':n}

    from .media import InstallConsent
    @app.post('/api/maintenance/install-all')
    def install_all(body:InstallConsent):
        if not body.confirmed:raise HTTPException(400,'Explicit compatibility confirmation required.')
        with connect(cfg.db) as c:
            n=c.execute("UPDATE download_jobs SET status='install_queued',current_stage='install_queued',error_message=NULL WHERE status='media_ready' AND id IN (SELECT job_id FROM staged_downloads)").rowcount
        return {'queued':n}
