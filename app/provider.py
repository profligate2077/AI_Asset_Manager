"""Independent provider boundary. Supports the verified model metadata endpoints on both Civitai domains."""
import re, os
from urllib.parse import urlsplit, parse_qs
from dataclasses import dataclass
from typing import Protocol
import httpx

@dataclass(frozen=True)
class ModelRef:
    host: str
    model_id: str
    version_id: str | None
    url: str

class Provider(Protocol):
    def fetch(self, ref: ModelRef) -> dict: ...

def parse_ref(value):
    value=value.strip()
    if re.fullmatch(r'[1-9][0-9]{0,18}',value):
        value='https://civitai.com/models/'+value
    try:
        p=urlsplit(value)
        host=p.hostname
        if p.scheme!='https' or host not in ('civitai.com','civitai.red','www.civitai.com','www.civitai.red') or p.username or p.password or p.port is not None:
            raise ValueError()
        m=re.fullmatch(r'/models/([1-9][0-9]{0,18})(?:/[^/]+)?/?',p.path)
        q=parse_qs(p.query,keep_blank_values=True)
        v=q.get('modelVersionId',[])
        if not m or (v and (len(v)!=1 or not re.fullmatch(r'[1-9][0-9]{0,18}',v[0]))): raise ValueError()
        # Reject credential-bearing and unknown query parameters, rather than persist secrets.
        if set(q)-{'modelVersionId'}: raise ValueError()
        return ModelRef(host.removeprefix('www.'),m[1],v[0] if v else None,value)
    except (ValueError,TypeError):
        raise ValueError('Use an HTTPS Civitai model URL with optional modelVersionId, or a numeric .com model ID.') from None

def validate_batch(text):
    rows=[]; seen=set(); models=set()
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    if len(lines)>100: raise ValueError('Maximum 100 entries per batch.')
    for value in lines:
        try:
            r=parse_ref(value); key=(r.host,r.model_id,r.version_id); mk=key[:2]
            status='duplicate' if key in seen else 'valid'
            rows.append(dict(host=r.host,model_id=r.model_id,version_id=r.version_id,url=r.url,status=status,repeated_model=mk in models))
            seen.add(key); models.add(mk)
        except ValueError as e: rows.append(dict(status='invalid',error=str(e)))
    return rows

def normalize(raw,ref):
    if not isinstance(raw,dict) or str(raw.get('id'))!=ref.model_id or not raw.get('name'): raise ValueError('Unexpected model response.')
    versions=[]
    for v in raw.get('modelVersions') or []:
        if v.get('id') is None: continue
        files=[]
        for f in v.get('files') or []:
            if not f.get('name') or f.get('id') is None: continue
            meta=f.get('metadata') or {}
            files.append(dict(id=str(f['id']),name=f['name'],primary=f.get('primary') is True,size_kb=f.get('sizeKB'),format=meta.get('format'),precision=meta.get('fp'),sha256=(f.get('hashes') or {}).get('SHA256')))
        previews=[dict(id=str(im['id']) if im.get('id') is not None else None,order=i,width=im.get('width'),height=im.get('height')) for i,im in enumerate(v.get('images') or []) if im.get('type','image')=='image' and im.get('url')]
        versions.append(dict(id=str(v['id']),name=v.get('name'),base_model=v.get('baseModel'),description=v.get('description'),published_at=v.get('publishedAt'),trigger_words=v.get('trainedWords') or [],files=files,previews=previews))
    return dict(id=ref.model_id,name=raw['name'],creator=(raw.get('creator') or {}).get('username'),type=raw.get('type'),description=raw.get('description'),tags=raw.get('tags') or [],source_url=ref.url,requested_version=ref.version_id,versions=versions)

class CivitaiProvider:
    def __init__(self,token=None,transport=None): self.token=token; self.transport=transport
    def fetch(self,ref):
        if ref.host not in ('civitai.com','civitai.red'): raise ValueError('Unsupported provider host.')
        headers={'Authorization':'Bearer '+self.token} if self.token else {}
        try:
            with httpx.Client(timeout=15,follow_redirects=False,transport=self.transport,headers=headers,trust_env=False) as c:
                r=c.get('https://'+ref.host+'/api/v1/models/'+ref.model_id)
                if r.status_code==429: raise ValueError('Rate limited. Retry later.')
                if r.status_code in (401,403): raise ValueError('Access denied. Check your API credential and permissions.')
                if r.status_code!=200: raise ValueError(f'Provider returned HTTP {r.status_code}.')
                return normalize(r.json(),ref)
        except httpx.HTTPError: raise ValueError('Provider network request failed.') from None
        except (TypeError,KeyError,AttributeError): raise ValueError('Unexpected provider response.') from None

def get_token():
    if os.getenv('CAM_CIVITAI_TOKEN'): return os.environ['CAM_CIVITAI_TOKEN']
    try:
        import keyring
        from keyring.backends.Windows import WinVaultKeyring
        if os.name=='nt': return WinVaultKeyring().get_password('AI Asset Manager','civitai.com')
    except Exception: pass
    return None
