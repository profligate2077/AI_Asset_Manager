from fastapi.testclient import TestClient
from app.main import create_app
from app.review import safe_name,model_type,Sidecar
from app.db import connect,migrate,SCHEMA
from app.config import Config
import pytest

def model():
    return dict(id='123',name='Example',creator='Artist',type='LORA',tags=['character'],source_url='https://civitai.com/models/123',requested=[],selected={'10':['20']},versions=[dict(id='10',name='v1',base_model='Illustrious XL',trigger_words=['example'],files=[dict(id='20',name='example.safetensors',primary=True)],previews=[])])
def test_review(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w=c.get('/api/review').json();w['models']=[model()]
        w=c.post('/api/review/generate',json=w).json();d=w['models'][0]['documents']['10:20'];assert d['edited']['sd version']=='xl';assert 'Character' in d['path'];assert 'Version_10' in d['path']
        d['edited']['notes']='My notes';w=c.put('/api/review',json=w).json();w=c.post('/api/review/generate',json=w).json();assert w['models'][0]['documents']['10:20']['edited']['notes']=='My notes'
        w=c.post('/api/review/approve',json=w).json();assert w['approved'];assert not c.get('/api/jobs').json()
        assert c.put('/api/review',json={'models':[],'revision':0}).status_code==409
        w['models'][0]['documents']['10:20']['edited']['preferred weight']='bad';w=c.put('/api/review',json=w).json();assert not w['approved'];assert c.post('/api/review/approve',json=w).status_code==422
    with TestClient(create_app(tmp_path)) as c:assert c.get('/api/review').json()['models'][0]['documents']['10:20']['edited']['notes']=='My notes'

def test_migration(tmp_path):
    cfg=Config(tmp_path)
    with connect(cfg.db) as c:c.executescript(SCHEMA+'PRAGMA user_version=1;')
    migrate(cfg.db);assert list((tmp_path/'backups').glob('pre-v2-*.db'))
    with connect(cfg.db) as c:assert c.execute('SELECT count(*) FROM categories').fetchone()[0]==5

def test_category_rule(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        assert c.post('/api/categories',json={'name':'../bad'}).status_code==422
        assert c.post('/api/categories',json={'name':'Vehicles'}).status_code==200
        cat=next(x for x in c.get('/api/categories').json() if x['name']=='Vehicles')
        assert c.post('/api/rules',json={'rule_name':'Cars','match_field':'name','match_value':'Example','category_id':cat['id']}).status_code==200
        m=model();m['tags']=[];w=c.post('/api/review/generate',json={'models':[m],'revision':0}).json();assert w['models'][0]['category_id']==cat['id']
@pytest.mark.parametrize('name',['CON','..','a/b','a:b','NUL.txt'])
def test_names(name):
    assert safe_name(name)!=name
