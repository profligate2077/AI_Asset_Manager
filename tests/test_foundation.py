from fastapi.testclient import TestClient
from app.main import create_app
from app.db import connect,migrate
from app.config import Config

def test_api(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        assert c.get('/').status_code==200
        assert c.get('/api/dashboard').json()['models']==0
        assert len(c.get('/api/categories').json())==5
        s=c.get('/api/settings').json(); assert s['webp_width']==416
        s['model_root']=str(tmp_path/'models'); assert c.put('/api/settings',json=s).status_code==200
        assert c.get('/api/paths').json()['model_root_creatable']
        s['mappings']['LoRA']='../bad'; assert c.put('/api/settings',json=s).status_code==422
        assert c.put('/api/settings',json=s,headers={'origin':'https://bad.example'}).status_code==403

def test_database(tmp_path):
    cfg=Config(tmp_path); migrate(cfg.db); migrate(cfg.db)
    with connect(cfg.db) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==3
        assert c.execute('PRAGMA foreign_keys').fetchone()[0]==1
        assert c.execute('SELECT count(*) FROM categories').fetchone()[0]==5
    assert not (tmp_path/'photos.db').exists()
