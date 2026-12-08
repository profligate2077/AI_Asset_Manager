"""Persistent review workspace. No downloads or filesystem writes to Forge."""
import json,re,math
from pathlib import PureWindowsPath, PurePosixPath
from pydantic import BaseModel, ConfigDict, Field, StrictStr, StrictFloat
from fastapi import HTTPException
from .db import connect

class Sidecar(BaseModel):
    model_config=ConfigDict(extra='forbid',populate_by_name=False,allow_inf_nan=False)
    description: StrictStr
    sd_version: StrictStr=Field(alias='sd version')
    activation_text: StrictStr=Field(alias='activation text')
    preferred_weight: StrictFloat=Field(alias='preferred weight')
    negative_text: StrictStr=Field(alias='negative text')
    notes: StrictStr

class Workspace(BaseModel):
    models: list[dict]=Field(max_length=100)
    revision: int=Field(ge=0)

class CategoryInput(BaseModel):
    name: str=Field(min_length=1,max_length=80)

class RuleInput(BaseModel):
    rule_name: str=Field(min_length=1,max_length=100)
    match_field: str
    match_value: str=Field(min_length=1,max_length=200)
    category_id: int
    priority: int=100
    is_enabled: bool=True

TYPE_ALIASES={'lora':'LoRA','locon':'LoRA','checkpoint':'Checkpoint','textualinversion':'Textual Inversion / Embedding','embedding':'Textual Inversion / Embedding','hypernetwork':'Uncategorized','controlnet':'ControlNet','controlnetpreprocessor':'ControlNet Preprocessor','upscaler':'Upscaler / ESRGAN','esrgan':'Upscaler / ESRGAN','vae':'VAE','textencoder':'Text Encoder','diffusers':'Diffusers'}
def model_type(value): return TYPE_ALIASES.get(re.sub(r'[^a-z]','',str(value or '').lower()),'Uncategorized')
def safe_name(value):
    s=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',str(value)).strip(' .')[:100].rstrip(' .') or 'Unnamed'
    if PureWindowsPath(s).is_reserved(): s='_'+s
    return s

def classify(m,categories,rules):
    cats={x['name'].casefold():x['id'] for x in categories if x['is_active']}
    tags=[str(t).casefold() for t in m.get('tags',[])]
    for field in (tags,[m.get('description') or ''],[m.get('name') or '']):
        matches={cid for name,cid in cats.items() if name!='uncategorized' and any(re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)',str(t),re.I) for t in field)}
        if len(matches)==1:return matches.pop()
        if len(matches)>1:return cats.get('uncategorized')
    for r in rules:
        value=m.get(r['match_field'],'')
        if r['is_enabled'] and r['category_id'] in cats.values() and r['match_value'].casefold() in str(value).casefold():return r['category_id']
    if model_type(m.get('type'))=='Checkpoint':return cats.get('checkpoint',cats.get('uncategorized'))
    return cats.get('uncategorized')

def generate(m,v,f,category,settings):
    base=(v.get('base_model') or '').casefold()
    normalized=next((val for key,val in settings.base_model_mappings.items() if key.casefold()==base),'')
    text='\n'.join(f'{k}: {val or ""}' for k,val in [('Model Version',v.get('name')),('Artist',m.get('creator')),('Type',model_type(m.get('type'))),('Category',category),('Tags',', '.join(m.get('tags',[]))),('Model',m['id']),('Version ID',v['id']),('Link',m.get('source_url'))])
    return {'description':text,'sd version':normalized,'activation text':', '.join(v.get('trigger_words',[])),'preferred weight':settings.preferred_weight,'negative text':'','notes':''}

def destination(m,v,f,category,settings):
    root=settings.model_root
    P=PureWindowsPath if PureWindowsPath(root).is_absolute() else PurePosixPath
    folder=safe_name(m['name'])+'_'+safe_name(m['id'])
    filename=safe_name(f['name'])
    stem,ext=PureWindowsPath(filename).stem,PureWindowsPath(filename).suffix
    filename=f'{stem}_{safe_name(f["id"])}{ext}'
    return str(P(root)/settings.mappings.get(model_type(m.get('type')),'Uncategorized')/safe_name(category)/folder/('Version_'+safe_name(v['id']))/filename)

def install_routes(app,cfg):
    def read(c):
        r=c.execute('SELECT revision,payload,approved FROM review_workspace WHERE id=1').fetchone()
        return {'revision':r['revision'],'models':json.loads(r['payload']),'approved':bool(r['approved'])}
    @app.get('/api/review')
    def get_review():
        with connect(cfg.db) as c:return read(c)
    @app.put('/api/review')
    def save_review(body:Workspace):
        try: payload=json.dumps(body.models,allow_nan=False)
        except (ValueError,TypeError):raise HTTPException(422,'Invalid workspace')
        if len(payload)>10_000_000:raise HTTPException(413,'Workspace too large')
        with connect(cfg.db) as c:
            result=c.execute('UPDATE review_workspace SET revision=revision+1,payload=?,approved=0 WHERE id=1 AND revision=?',(payload,body.revision))
            if not result.rowcount:raise HTTPException(409,'Workspace changed; reload before editing.')
            return read(c)
    @app.post('/api/review/generate')
    def generate_review(body:Workspace):
        settings=cfg.load()
        with connect(cfg.db) as c:
            cats=[dict(r) for r in c.execute('SELECT * FROM categories')];rules=[dict(r) for r in c.execute('SELECT * FROM classification_rules ORDER BY priority,id')]
        names={r['id']:r['name'] for r in cats if r['is_active']}
        try:
            for m in body.models:
                if m.get('category_id') not in names:m['category_id']=classify(m,cats,rules)
                category=names[m['category_id']]; m['normalized_type']=model_type(m.get('type'))
                docs=m.setdefault('documents',{});selected=m.get('selected',{})
                for v in m['versions']:
                    for f in v['files']:
                        if f['id'] not in selected.get(v['id'],[]):continue
                        key=v['id']+':'+f['id'];generated=generate(m,v,f,category,settings)
                        doc=docs.setdefault(key,{'edited':generated});
                        if doc.get('edited')==doc.get('generated'):doc['edited']=generated
                        doc['generated']=generated;doc['path']=destination(m,v,f,category,settings)
        except (KeyError,TypeError,ValueError):raise HTTPException(422,'Invalid model selection') from None
        return save_review(body)
    @app.post('/api/review/approve')
    def approve(body:Workspace):
        # Approval only marks a draft; a future engine must independently validate trusted provider records and paths.
        count=0;paths=set();settings=cfg.load()
        with connect(cfg.db) as c:names={r['id']:r['name'] for r in c.execute('SELECT * FROM categories WHERE is_active=1')}
        try:
            for m in body.models:
                for vid,ids in m.get('selected',{}).items():
                    if not ids:raise ValueError('Select at least one file for each selected version.')
                    v=next(v for v in m['versions'] if v['id']==vid)
                    for fid in ids:
                        if not any(f['id']==fid for f in v['files']):raise ValueError('Unknown file selection.')
                        doc=m['documents'][vid+':'+fid];Sidecar.model_validate(doc['edited']);f=next(f for f in v['files'] if f['id']==fid);expected=destination(m,v,f,names[m['category_id']],settings)
                        if doc['path']!=expected or doc['generated']!=generate(m,v,f,names[m['category_id']],settings):raise ValueError('Regenerate stale documents.')
                        path=expected.casefold()
                        if path in paths:raise ValueError('Duplicate destination.')
                        paths.add(path);count+=1
            if not count:raise ValueError('Select at least one file.')
        except (KeyError,TypeError,ValueError,StopIteration):raise HTTPException(422,'Approval requires valid JSON and distinct generated destinations for every selected file.') from None
        with connect(cfg.db) as c:
            r=c.execute('UPDATE review_workspace SET revision=revision+1,approved=1 WHERE id=1 AND revision=? AND payload=?',(body.revision,json.dumps(body.models,allow_nan=False)))
            if not r.rowcount:raise HTTPException(409,'Save or regenerate the workspace before approval.')
            return read(c)
    @app.post('/api/categories')
    def add_category(body:CategoryInput):
        import sqlite3
        name=body.name.strip()
        if not name or safe_name(name)!=name:raise HTTPException(422,'Use a safe category name.')
        try:
            with connect(cfg.db) as c:
                if c.execute('SELECT id FROM categories WHERE lower(name)=lower(?)',(name,)).fetchone():raise HTTPException(409,'Category already exists.')
                c.execute('INSERT INTO categories(name,sort_order) VALUES (?,100)',(name,))
        except sqlite3.IntegrityError:raise HTTPException(409,'Category already exists.')
        return {'ok':True}
    @app.get('/api/rules')
    def rules():
        with connect(cfg.db) as c:return [dict(r) for r in c.execute('SELECT * FROM classification_rules ORDER BY priority,id')]
    @app.post('/api/rules')
    @app.put('/api/rules/{rule_id}')
    def save_rule(body:RuleInput,rule_id:int|None=None):
        if body.match_field not in ('tags','description','name','type'):raise HTTPException(422,'Invalid match field')
        values=(body.rule_name,body.match_field,'contains',body.match_value,body.category_id,body.priority,int(body.is_enabled))
        with connect(cfg.db) as c:
            if not c.execute('SELECT id FROM categories WHERE id=? AND is_active=1',(body.category_id,)).fetchone():raise HTTPException(422,'Unknown category')
            if rule_id is None:c.execute('INSERT INTO classification_rules(rule_name,match_field,match_type,match_value,category_id,priority,is_enabled) VALUES (?,?,?,?,?,?,?)',values)
            elif not c.execute('UPDATE classification_rules SET rule_name=?,match_field=?,match_type=?,match_value=?,category_id=?,priority=?,is_enabled=? WHERE id=?',(*values,rule_id)).rowcount:raise HTTPException(404,'Rule not found')
        return {'ok':True}
