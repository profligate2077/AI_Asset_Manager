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

def test_recoverable_delete(tmp_path):
    root=tmp_path/'forge';root.mkdir();p=root/'manifest.safetensors';p.write_bytes(b'model');p.with_suffix('.json').write_text('{}');p.with_suffix('.webp').write_bytes(b'preview');other=root/'other.safetensors';other.write_bytes(b'other')
    with TestClient(create_app(tmp_path/'data')) as c:
        s=c.get('/api/settings').json();s['model_root']=str(root);assert c.put('/api/settings',json=s).status_code==200
        fid=c.post('/api/maintenance/register',json={'path':str(p)}).json()['id']
        assert c.post(f'/api/catalog/{fid}/delete',json={'confirmed':False}).status_code==400
        shared=p.with_suffix('.ckpt');shared.write_bytes(b'other format')
        assert c.post(f'/api/catalog/{fid}/delete',json={'confirmed':True}).status_code==409
        shared.unlink()
        r=c.post(f'/api/catalog/{fid}/delete',json={'confirmed':True});assert r.status_code==200,r.text
        from pathlib import Path
        trash=Path(r.json()['recovery_folder']);assert (trash/'assets'/p.name).read_bytes()==b'model';assert (trash/'assets'/'manifest.json').read_text()=='{}';assert (trash/'manifest.json').is_file()
        assert not p.exists() and not p.with_suffix('.json').exists() and not p.with_suffix('.webp').exists() and other.exists()
        assert c.get('/api/catalog').json()==[] and c.get('/api/dashboard').json()['models']==0
        p.write_bytes(b'model');assert c.post('/api/maintenance/register',json={'path':str(p)}).status_code==200
