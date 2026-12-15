import base64
import httpx
import pytest
from fastapi.testclient import TestClient
from app import main

@pytest.fixture
def client(monkeypatch):
    for name in ('AI_BASE_URL','AI_API_KEY','AI_MODEL','GITHUB_TOKEN','DATABASE_URL','EMBEDDING_MODEL','REQUIRE_AUTH_FOR_CHAT','GITHUB_CLIENT_ID','GITHUB_CLIENT_SECRET','SESSION_SECRET','GITHUB_CALLBACK_URL'):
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
    main._inventory_cache.clear()
    main._blob_cache.clear()
    main.app.middleware_stack = None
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


def test_auth_disabled(client):
    assert client.get('/api/auth/me').json()=={'enabled':False,'user':None}
    assert client.get('/api/auth/login').status_code==503

def test_status(client):
    assert client.get('/api/status').json()['database']=='not_configured'

def test_cross_site(client):
    assert client.post('/api/analyze',headers={'sec-fetch-site':'cross-site'},json={'repository':'demo/sample'}).status_code==403

def test_large_body(client):
    assert client.post('/api/analyze',content='x'*9000).status_code==413

def test_auth_required(client,monkeypatch):
    monkeypatch.setenv('REQUIRE_AUTH_FOR_CHAT','1')
    assert client.post('/api/chat',json={'repository':'demo/sample','question':'hello'}).status_code==401

def test_oauth_state(client,monkeypatch):
    monkeypatch.setenv('GITHUB_CLIENT_ID','test-id')
    monkeypatch.setenv('GITHUB_CLIENT_SECRET','test-secret')
    monkeypatch.setenv('SESSION_SECRET','x'*64)
    monkeypatch.setenv('GITHUB_CALLBACK_URL','https://testserver/api/auth/callback')
    r=client.get('/api/auth/login',follow_redirects=False)
    assert r.status_code==303 and r.headers['location'].startswith('https://github.com/login/oauth/authorize?')
    assert 'HttpOnly' in r.headers['set-cookie'] and 'Secure' in r.headers['set-cookie']
    assert client.get('/api/auth/callback?code=fake&state=wrong').status_code==400


def test_cache_reuses_public_inventory_and_blobs(client, monkeypatch):
    import asyncio
    original = main.get_json
    calls = []
    async def counted(client, path, **params):
        calls.append(path)
        return await original(client, path, **params)
    monkeypatch.setattr(main, "get_json", counted)
    first = client.post('/api/chat', json={'repository':'demo/sample','question':'main source code'})
    count = len(calls)
    second = client.post('/api/chat', json={'repository':'demo/sample','question':'main source code'})
    assert first.status_code == second.status_code == 200
    assert count == 5 and len(calls) == count
