"""Public collection metadata and user-supplied member links; no undocumented membership calls."""
import re
from urllib.parse import urlsplit
import httpx
from .provider import parse_ref


def parse_collection(value):
    try:
        p=urlsplit(value.strip()); host=p.hostname
        m=re.fullmatch(r'/collections/([1-9][0-9]{0,9})(?:/[^/]+)?/?',p.path)
        if p.scheme!='https' or host not in ('civitai.com','civitai.red','www.civitai.com','www.civitai.red') or p.username or p.password or p.port is not None or p.query or not m or int(m[1])>2147483647:
            raise ValueError()
        return host.removeprefix('www.'),m[1]
    except (ValueError,TypeError):
        raise ValueError('Enter an HTTPS Civitai collection URL without query parameters.') from None


def collection_info(value,transport=None):
    host,cid=parse_collection(value)
    try:
        with httpx.Client(timeout=15,follow_redirects=False,trust_env=False,transport=transport) as client:
            r=client.get(f'https://{host}/api/v1/collections/{cid}')
            if r.status_code==404: raise ValueError('Collection is missing, private, or unavailable through the public API.')
            if r.status_code==429: raise ValueError('Rate limited. Retry later.')
            if r.status_code!=200: raise ValueError(f'Collection API returned HTTP {r.status_code}.')
            data=r.json()
        if not isinstance(data,dict) or str(data.get('id'))!=cid or not isinstance(data.get('name'),str): raise ValueError('Unexpected collection response.')
        if data.get('type')!='Model': raise ValueError('This is not a model collection.')
        return {'id':cid,'name':data['name'],'host':host,'membership_available':False}
    except httpx.HTTPError: raise ValueError('Collection API network request failed.') from None
    except (TypeError,KeyError,AttributeError): raise ValueError('Unexpected collection response.') from None


def member_links(collection_url,text):
    host,_=parse_collection(collection_url)
    links=[]; seen=set(); ignored=0
    for line in text.splitlines():
        line=line.strip()
        if not line: continue
        if line.startswith('/models/'): line='https://'+host+line
        try:
            ref=parse_ref(line)
            if not line.startswith('https://') or ref.host!=host: raise ValueError()
        except ValueError:
            ignored+=1; continue
        key=(ref.model_id,ref.version_id)
        if key in seen: continue
        seen.add(key)
        links.append(f'https://{host}/models/{ref.model_id}'+(f'?modelVersionId={ref.version_id}' if ref.version_id else ''))
    return {'links':links,'ignored':ignored}
