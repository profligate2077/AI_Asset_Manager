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
