"""Public collection metadata and user-supplied member links; no undocumented membership calls."""
import re
from html.parser import HTMLParser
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


def collection_info(value,transport=None,token=None):
    host,cid=parse_collection(value)
    try:
        with httpx.Client(timeout=15,follow_redirects=False,trust_env=False,transport=transport) as client:
            r=client.get(f'https://{host}/api/v1/collections/{cid}',headers={'Authorization':f'Bearer {token}'} if token else {})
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


class CollectionHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links=[]
        self.canonical=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='link' and a.get('rel')=='canonical': self.canonical=a.get('href')
        if tag=='a' and a.get('href'): self.links.append(a['href'])


def html_members(collection_url,html):
    host,cid=parse_collection(collection_url)
    if len(html)>8_000_000: raise ValueError('HTML exceeds 8 million characters.')
    parser=CollectionHTML(); parser.feed(html); parser.close()
    if parser.canonical:
        _,actual=parse_collection(parser.canonical)
        if actual!=cid: raise ValueError('HTML belongs to a different collection.')
    links=[]; seen=set()
    for href in parser.links:
        if href.startswith('/models/'): href='https://'+host+href
        try:
            if not href.startswith('https://'): continue
            r=parse_ref(href)
        except ValueError: continue
        key=(r.model_id,r.version_id)
        if key in seen: continue
        seen.add(key)
        links.append(f'https://{host}/models/{r.model_id}'+(f'?modelVersionId={r.version_id}' if r.version_id else ''))
    return {'links':links,'snapshot_only':True,'collection_id':cid}
