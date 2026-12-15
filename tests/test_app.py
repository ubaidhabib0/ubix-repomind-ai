import base64
import httpx
import pytest
from fastapi.testclient import TestClient
from app import main

@pytest.fixture
def client(monkeypatch):
    for name in ('AI_BASE_URL','AI_API_KEY','AI_MODEL','GITHUB_TOKEN','DATABASE_URL','EMBEDDING_MODEL'):
        monkeypatch.delenv(name,raising=False)
    def handler(r):
        path=r.url.path
        if path=='/repos/demo/sample': return httpx.Response(200,json={'default_branch':'main','description':'Demo','stargazers_count':5,'private':False})
        if path.endswith('/commits/main'): return httpx.Response(200,json={'sha':'abc123'})
        if path.endswith('/git/trees/abc123'): return httpx.Response(200,json={'tree':[{'type':'blob','path':'src/main.py','mode':'100644','size':20,'sha':'file1'},{'type':'blob','path':'README.md','mode':'100644','size':20,'sha':'file2'},{'type':'blob','path':'.env','mode':'100644','size':20,'sha':'secret'}]})
        if '/git/blobs/' in path:
            assert not path.endswith('secret')
            return httpx.Response(200,json={'encoding':'base64','content':base64.b64encode(b'Example source code').decode()})
        return httpx.Response(404)
    monkeypatch.setattr(main,'github_client',lambda:httpx.AsyncClient(base_url=main.API,transport=httpx.MockTransport(handler)))
    return TestClient(main.app)

def test_home(client): assert 'RepoMind' in client.get('/').text

def test_health(client): assert client.get('/api/health').json()=={'status':'ok','ai_enabled':False}

@pytest.mark.parametrize('url',['https://github.com/demo/sample.git','github.com/demo/sample'])
def test_analyze(client,url):
    r=client.post('/api/analyze',json={'repository':url})
    assert r.status_code==200
    assert r.json()['files']==3 and r.json()['commit']=='abc123'
    assert {'name':'Python','count':1} in r.json()['languages']

@pytest.mark.parametrize('url',['http://github.com/demo/sample','https://evil.com/demo/sample','https://github.com@evil.com/demo/sample','demo/../sample','demo/..','https://github.com/demo/sample/issues'])
def test_invalid(client,url): assert client.post('/api/analyze',json={'repository':url}).status_code==400

def test_missing(client): assert client.post('/api/analyze',json={'repository':'demo/missing'}).status_code==404

def test_chat(client):
    r=client.post('/api/chat',json={'repository':'demo/sample','question':'main source code'})
    assert r.status_code==200
    assert r.json()['mode']=='search' and 'Example source code' in r.json()['answer']
    assert all('.env' not in s['path'] for s in r.json()['sources'])
