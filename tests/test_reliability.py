"""Regression coverage for quota errors, concurrent lookups and source quality."""
import asyncio
import base64
import json
import time

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    for name in ('AI_BASE_URL', 'AI_API_KEY', 'AI_MODEL', 'GITHUB_TOKEN',
                 'DATABASE_URL', 'EMBEDDING_MODEL', 'EMBEDDING_BASE_URL',
                 'EMBEDDING_API_KEY', 'REQUIRE_AUTH_FOR_CHAT', 'GITHUB_CLIENT_ID',
                 'GITHUB_CLIENT_SECRET', 'SESSION_SECRET', 'GITHUB_CALLBACK_URL'):
        monkeypatch.delenv(name, raising=False)
    tables = (main._inventory_cache, main._blob_cache, main._inventory_locks,
              main._blob_locks, main._github_cooldowns, main._provider_cooldowns)
    for table in tables:
        table.clear()
    main.app.middleware_stack = None
    yield
    for table in tables:
        table.clear()


def mock_clients(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(main.httpx, 'AsyncClient',
                        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))


@pytest.mark.parametrize('token,expected', [('', 'oauth_app'), ('existing-read-token', 'token')])
def test_existing_credentials_authenticate_public_reads(monkeypatch, token, expected):
    monkeypatch.setenv('GITHUB_CLIENT_ID', 'existing-id')
    monkeypatch.setenv('GITHUB_CLIENT_SECRET', 'existing-secret')
    if token:
        monkeypatch.setenv('GITHUB_TOKEN', token)
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={'private': False})

    mock_clients(monkeypatch, handler)

    async def run():
        async with main.github_client() as client:
            await main.get_json(client, '/repos/demo/sample')
            for path in ('https://attacker.invalid/repos/demo/sample', '//attacker.invalid/repos/demo/sample'):
                with pytest.raises(HTTPException):
                    await main.get_json(client, path)

    asyncio.run(run())
    assert main.github_auth_mode() == expected
    assert len(captured) == 1 and captured[0].url.host == 'api.github.com'
    auth = captured[0].headers['authorization']
    if token:
        assert auth == 'Bearer existing-read-token'
    else:
        assert base64.b64decode(auth.removeprefix('Basic ')).decode() == 'existing-id:existing-secret'


def test_git_rate_limit_honors_reset_and_stops_repeated_requests():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(403, headers={'x-ratelimit-remaining': '0',
                                            'x-ratelimit-reset': str(int(time.time()) + 90)},
                              json={'message': 'API rate limit exceeded'})

    async def run():
        async with httpx.AsyncClient(base_url=main.API, transport=httpx.MockTransport(handler)) as client:
            for path in ('/repos/demo/sample', '/repos/demo/another'):
                with pytest.raises(HTTPException) as error:
                    await main.get_json(client, path)
                assert error.value.status_code == 429
                assert 88 <= int(error.value.headers['Retry-After']) <= 90
                assert error.value.headers['X-Error-Code'] == 'github_rate_limit'

    asyncio.run(run())
    assert len(calls) == 1


def test_git_permission_denial_is_not_reported_as_quota_exhaustion():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(403, json={'message': 'Resource not accessible by integration',
                                        'debug': 'upstream-secret-value'})

    async def run():
        async with httpx.AsyncClient(base_url=main.API, transport=httpx.MockTransport(handler)) as client:
            for _ in range(2):
                with pytest.raises(HTTPException) as error:
                    await main.get_json(client, '/repos/demo/sample')
                assert error.value.status_code == 403
                assert 'Retry-After' not in error.value.headers
                assert 'upstream-secret-value' not in error.value.detail

    asyncio.run(run())
    assert len(calls) == 2


def test_server_credentials_rejected_does_not_request_user_login():
    async def run():
        async with httpx.AsyncClient(base_url=main.API, transport=httpx.MockTransport(
                lambda request: httpx.Response(401, json={'message': 'Bad credentials', 'token': 'secret'}))) as client:
            with pytest.raises(HTTPException) as error:
                await main.get_json(client, '/repos/demo/sample')
            assert error.value.status_code == 502
            assert error.value.headers['X-Error-Code'] == 'github_authentication_failed'
            assert 'secret' not in error.value.detail
    asyncio.run(run())


def test_concurrent_inventory_and_blob_reads_share_successful_loads():
    calls = []

    async def handler(request):
        calls.append(request.url.path)
        await asyncio.sleep(0.005)
        if request.url.path.endswith('/commits/main'):
            return httpx.Response(200, json={'sha': 'abc123'})
        if '/git/trees/' in request.url.path:
            return httpx.Response(200, json={'tree': []})
        if '/git/blobs/' in request.url.path:
            return httpx.Response(200, json={'encoding': 'base64', 'content': base64.b64encode(b'public source').decode()})
        return httpx.Response(200, json={'private': False, 'default_branch': 'main'})

    async def run():
        async with httpx.AsyncClient(base_url=main.API, transport=httpx.MockTransport(handler)) as client:
            inventories = await asyncio.gather(*(main.inventory(client, 'demo/sample') for _ in range(8)))
            blobs = await asyncio.gather(*(main.public_blob(client, 'demo/sample', 'blob123') for _ in range(8)))
        assert all(result[1] == 'abc123' for result in inventories)
        assert blobs == ['public source'] * 8
        assert not main._inventory_locks and not main._blob_locks

    asyncio.run(run())
    assert len(calls) == 4


def test_private_repository_cannot_fill_the_public_inventory_cache():
    calls = []
    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={'private': True, 'default_branch': 'main'})
    async def run():
        async with httpx.AsyncClient(base_url=main.API, transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(HTTPException) as error:
                await main.inventory(client, 'demo/private')
            assert error.value.status_code == 403
    asyncio.run(run())
    assert calls == ['/repos/demo/private'] and not main._inventory_cache


def test_database_question_selects_runtime_storage_instead_of_only_manifests():
    paths = ['Dockerfile', 'README.md', 'app/auth.py', 'app/main.py', 'app/safety.py',
             'app/storage.py', 'database/schema.sql', 'frontend/package.json',
             'requirements.txt', 'tests/test_app.py', 'tests/test_embeddings.py']
    files = [{'path': path, 'mode': '100644', 'size': 1000} for path in paths]
    question = ('Explain how database connection, analysis caching, and vector similarity search '
                'are implemented. Cite the runtime functions and files.')
    selected = {item['path'] for item in main.rank_files(files, question)}
    assert {'app/storage.py', 'database/schema.sql', 'app/main.py'} <= selected


def test_source_windows_include_runtime_code_beyond_old_prefix_limit():
    data = '# Unrelated introductory comment\n' * 220
    data += ('async def semantic_rank(question):\n'
             '    query_vector = embed(question)\n'
             '    return execute("SELECT path FROM source_chunks ORDER BY embedding <=> %s::vector", query_vector)\n')
    excerpt, start, end = main.source_excerpt(data, 'How does vector similarity search rank embeddings?')
    assert len(data) > 5500 and len(excerpt) <= 3600
    assert 'async def semantic_rank' in excerpt and 'embedding <=>' in excerpt
    assert start > 1 and end == len(data.splitlines())


def configure_ai(monkeypatch):
    monkeypatch.setenv('AI_BASE_URL', 'https://provider.example/v1')
    monkeypatch.setenv('AI_API_KEY', 'existing-provider-secret')
    monkeypatch.setenv('AI_MODEL', 'existing-model')
    monkeypatch.setattr(main.random, 'uniform', lambda low, high: 0)


@pytest.mark.parametrize('first', ['503', 'timeout'])
def test_transient_provider_failure_retries_once_then_returns_grounded_answer(monkeypatch, first):
    configure_ai(monkeypatch)
    captured = []
    def handler(request):
        captured.append(json.loads(request.content))
        if len(captured) == 1:
            if first == 'timeout':
                raise httpx.ReadTimeout('provider stalled', request=request)
            return httpx.Response(503)
        return httpx.Response(200, json={'choices': [{'message': {'content': 'The database connection uses connect() in app/storage.py.'}}]})
    mock_clients(monkeypatch, handler)
    evidence = [{'path': 'app/storage.py', 'excerpt': '14: async def connect(): pass'}]
    answer, notice, wait = asyncio.run(main.generate_answer('demo/sample', 'How does the database connect? Do not change keys.', evidence))
    assert len(captured) == 2 and 'connect()' in answer and not notice and wait == 0
    supplied = json.loads(captured[-1]['messages'][1]['content'])
    assert supplied['question'].startswith('How does the database connect?')
    assert supplied['source_evidence'] == evidence


@pytest.mark.parametrize('retry_after', [120, 7200])
def test_provider_quota_wait_is_not_ignored_or_retried_immediately(monkeypatch, retry_after):
    configure_ai(monkeypatch)
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={'Retry-After': str(retry_after)}, json={'error': 'existing-provider-secret'})
    mock_clients(monkeypatch, handler)
    async def run():
        for _ in range(2):
            answer, notice, wait = await main.generate_answer('demo/sample', 'Explain the API', [{'path': 'app.py', 'excerpt': 'source'}])
            assert answer is None and retry_after - 1 <= wait <= retry_after
            assert 'existing-provider-secret' not in notice
    asyncio.run(run())
    assert len(calls) == 1


def test_generation_has_wall_clock_deadline_even_for_stalled_transport(monkeypatch):
    configure_ai(monkeypatch)
    monkeypatch.setattr(main, 'GENERATION_BUDGET_SECONDS', 0.03)
    async def handler(request):
        await asyncio.Event().wait()
    mock_clients(monkeypatch, handler)
    started = time.monotonic()
    answer, notice, wait = asyncio.run(main.generate_answer('demo/sample', 'Explain source', [{'path': 'app.py', 'excerpt': 'source'}]))
    assert answer is None and 'time budget' in notice and wait == 5
    assert time.monotonic() - started < 1


def test_github_deadline_returns_upstream_timeout_not_body_timeout(monkeypatch):
    monkeypatch.setattr(main, 'GITHUB_BUDGET_SECONDS', 0.03)
    async def handler(request):
        await asyncio.Event().wait()
    mock_clients(monkeypatch, handler)
    with TestClient(main.app) as client:
        response = client.post('/api/analyze', json={'repository': 'demo/sample'})
    assert response.status_code == 504
    assert response.headers['x-error-code'] == 'github_timeout'


@pytest.mark.parametrize('question,provider_text,expected', [
    ('How does the database connect?',
     '```json\n{"answer":"Database connection uses connect().\\n\\nSee app/storage.py."}\n```',
     'Database connection uses connect().\n\nSee app/storage.py.'),
    ('How does the database connect?',
     '{"answer":"Database connection uses connect() in app/storage.py."}',
     'Database connection uses connect() in app/storage.py.'),
    ('Return the answer as JSON with one answer field.',
     '{"answer":"Database connection uses connect()."}',
     '{"answer":"Database connection uses connect()."}'),
    ('Show a JSON example of the response.',
     '```json\n{"answer":"Example response"}\n```',
     '```json\n{"answer":"Example response"}\n```'),
    ('Explain the repository response.',
     '```json\n{"mode":"ai","answer":"Example response"}\n```',
     '```json\n{"mode":"ai","answer":"Example response"}\n```'),
    ('How does the database connect?',
     '```python\nconfig = {"answer": "example"}\n```',
     '```python\nconfig = {"answer": "example"}\n```'),
    ('How does the database connect?',
     'The response contains an answer.\n```json\n{"answer":"Example"}\n```',
     'The response contains an answer.\n```json\n{"answer":"Example"}\n```'),
    ('How does the database connect?',
     '```json\n{"answer": "unfinished"\n```',
     '```json\n{"answer": "unfinished"\n```'),
    ('How does the database connect?', '{"answer":""}', '{"answer":""}'),
])
def test_provider_answer_format_preserves_code_and_unwraps_accidental_envelope(monkeypatch, question, provider_text, expected):
    configure_ai(monkeypatch)
    mock_clients(monkeypatch, lambda request: httpx.Response(200, json={
        'choices': [{'message': {'content': provider_text}}]}))
    answer, notice, wait = asyncio.run(main.generate_answer('demo/sample', question,
        [{'path': 'app/storage.py', 'excerpt': '13: async def connect(): pass'}]))
    assert answer == expected and notice == '' and wait == 0
