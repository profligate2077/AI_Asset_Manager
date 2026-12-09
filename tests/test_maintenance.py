import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.config import Config
from app.db import connect,migrate
from app.maintenance import backup,restore_offline,validate_database


def test_backup_restore(tmp_path):
    cfg=Config(tmp_path);migrate(cfg.db)
    with connect(cfg.db) as c:c.execute("INSERT INTO categories(name) VALUES ('Backup test')")
    path=backup(cfg);validate_database(path)
    with connect(cfg.db) as c:c.execute("DELETE FROM categories WHERE name='Backup test'")
    safety=restore_offline(cfg,path);validate_database(safety)
    with connect(cfg.db) as c:assert c.execute("SELECT 1 FROM categories WHERE name='Backup test'").fetchone()
    with pytest.raises(ValueError):restore_offline(cfg,cfg.db)
    bad=tmp_path/'bad.db';bad.write_bytes(b'not sqlite')
    import sqlite3
    with pytest.raises(sqlite3.Error):restore_offline(cfg,bad)


def test_maintenance_api(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        assert c.post('/api/maintenance/backup').status_code==200
        assert len(c.get('/api/maintenance/backups').json())==1
        assert c.post('/api/maintenance/install-all',json={'confirmed':False}).status_code==400
        assert c.post('/api/maintenance/install-all',json={'confirmed':True}).json()=={'queued':0}
        assert c.post('/api/maintenance/prepare-all').json()=={'queued':0}


def test_interrupted_media_install_and_batch(tmp_path):
    import json
    from test_downloads import approve, wait_job, transport, DATA, HASH
    from app.downloads import Source
    from app.media import target,read_job
    root=tmp_path/'forge';root.mkdir();cfg=Config(tmp_path/'data')
    with TestClient(create_app(cfg.root,Source(transport()))) as c:
        s=c.get('/api/settings').json();s['model_root']=str(root);c.put('/api/settings',json=s)
        w=approve(c);jid=c.post('/api/jobs/enqueue',json={'revision':w['revision']}).json()['job_ids'][0];wait_job(c,jid,'staged')
    staged=cfg.root/'downloads/temporary'/f'{jid}.verified'
    dest=target(cfg,read_job(cfg,jid));dest.parent.mkdir(parents=True);dest.write_bytes(b'partial')
    with connect(cfg.db) as db:
        db.execute("UPDATE download_jobs SET status='install_running' WHERE id=?",(jid,))
    with TestClient(create_app(cfg.root,Source(transport()))) as c:
        j=c.get('/api/jobs').json()[0];assert j['status']=='install_failed' and 'partial' in j['error_message']
        assert dest.read_bytes()==b'partial' and staged.read_bytes()==DATA
        assert c.post('/api/maintenance/install-all',json={'confirmed':True}).json()['queued']==0
    with connect(cfg.db) as db:db.execute("UPDATE download_jobs SET status='media_running' WHERE id=?",(jid,))
    with TestClient(create_app(cfg.root,Source(transport()))) as c:
        assert c.get('/api/jobs').json()[0]['status']=='media_failed'
        assert staged.read_bytes()==DATA
    with connect(cfg.db) as db:db.execute("UPDATE download_jobs SET status='staged' WHERE id=?",(jid,))
    with TestClient(create_app(cfg.root,Source(transport()))) as c:
        assert c.post('/api/maintenance/prepare-all').json()['queued']==1
        assert c.post('/api/maintenance/prepare-all').json()['queued']==0
