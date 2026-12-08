from fastapi.testclient import TestClient
from app.main import create_app
from PIL import Image
import json

def test_catalog_local_registration_edit_and_scan(tmp_path):
    root=tmp_path/'forge'; folder=root/'Lora';folder.mkdir(parents=True)
    p=folder/'test.safetensors';p.write_bytes(b'test model')
    metadata={'description':'Example','sd version':'xl','activation text':'example','preferred weight':0.8,'negative text':'','notes':''}
    p.with_suffix('.json').write_text(json.dumps(metadata));Image.new('RGB',(20,30)).save(p.with_suffix('.webp'))
    with TestClient(create_app(tmp_path/'data')) as c:
        s=c.get('/api/settings').json();s['model_root']=str(root);assert c.put('/api/settings',json=s).status_code==200
        assert c.get('/api/maintenance/scan').json()['unregistered']==[str(p)]
        fid=c.post('/api/maintenance/register',json={'path':str(p)}).json()['id']
        assert c.post('/api/maintenance/register',json={'path':str(p)}).status_code==409
        r=c.get('/api/catalog').json()[0];assert r['metadata']==metadata and r['webp_exists']
        assert c.get(f'/api/catalog/{fid}/preview').status_code==200
        assert c.post(f'/api/catalog/{fid}/verify').json()['matches']
        metadata['notes']='edited';assert c.put(f'/api/catalog/{fid}/metadata',json={'metadata':metadata}).status_code==200
        assert json.loads(p.with_suffix('.json').read_text())==metadata
        assert list((tmp_path/'data/backups').glob('metadata-*.json'))
        assert c.get('/api/maintenance/export?format=csv').status_code==200
        assert c.get('/api/maintenance/export').json()[0]['metadata']==metadata
        outside=tmp_path/'outside.safetensors';outside.write_bytes(b'outside');assert c.post('/api/maintenance/register',json={'path':str(outside)}).status_code==400
        p.with_suffix('.webp').unlink();assert len(c.get('/api/maintenance/scan').json()['missing'])==1
        assert c.get(f'/api/catalog/{fid}/preview').status_code==404
