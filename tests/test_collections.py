import httpx, pytest
from app.collections import collection_info,member_links,parse_collection

def test_collection():
    def response(req):
        assert str(req.url)=='https://civitai.red/api/v1/collections/10903506'
        assert 'authorization' not in req.headers
        return httpx.Response(200,json={'id':10903506,'name':'Example','type':'Model'})
    assert collection_info('https://civitai.red/collections/10903506',httpx.MockTransport(response))['membership_available'] is False
    with pytest.raises(ValueError): parse_collection('https://civitai.red.evil.test/collections/1')
    with pytest.raises(ValueError): collection_info('https://civitai.red/collections/1',httpx.MockTransport(lambda r:httpx.Response(404)))

def test_links():
    x=member_links('https://civitai.red/collections/1','/models/2/foo\nhttps://civitai.red/models/2\nhttps://civitai.red/models/2?modelVersionId=3\nhttps://civitai.com/models/2\nhttps://civitai.red/models/4?token=secret')
    assert x=={'links':['https://civitai.red/models/2','https://civitai.red/models/2?modelVersionId=3'],'ignored':2}

def test_html_members():
    from app.collections import html_members
    html='''<link rel="canonical" href="https://civitai.com/collections/1"><a href="/models/2/foo">A</a><a href="/models/2">duplicate</a><a href="https://civitai.com/models/3?modelVersionId=4">B</a><a href="https://evil.test/models/5">bad</a><script>"/models/6"</script><a href="/models/7?token=secret">bad</a>'''
    assert html_members('https://civitai.red/collections/1',html)['links']==['https://civitai.red/models/2','https://civitai.red/models/3?modelVersionId=4']
    with pytest.raises(ValueError): html_members('https://civitai.red/collections/2',html)

def test_collection_authenticated():
    def response(req):
        assert req.headers['authorization']=='Bearer fake-test'
        return httpx.Response(200,json={'id':1,'name':'Example','type':'Model'})
    assert collection_info('https://civitai.red/collections/1',httpx.MockTransport(response),token='fake-test')['name']=='Example'
