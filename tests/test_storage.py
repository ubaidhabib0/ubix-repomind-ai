import asyncio
import json
import httpx
import pytest
from app import storage


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def fetchall(self):
        return self.rows


class Connection:
    def __init__(self, rows, order):
        self.rows, self.order, self.writes = rows, order, []
        self.content = {path: content for path, content, raw in rows}
        self.concurrent_content = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, query, params=None):
        if query.startswith("SELECT path,content,embedding"):
            return Cursor(self.rows)
        if query.startswith("INSERT"):
            self.writes.append(params)
            self.content[params[2]] = params[3]
        if query.startswith("SELECT path,content FROM"):
            assert "embedding <=>" in query
            assert len(json.loads(params[-1])) == 384
            return Cursor([(path, self.concurrent_content.get(path, self.content[path])) for path in self.order])
        return Cursor([])


@pytest.fixture
def configured(monkeypatch):
    for name, value in {"DATABASE_URL": "test", "EMBEDDING_BASE_URL": "https://example.com/v1", "EMBEDDING_API_KEY": "test", "EMBEDDING_MODEL": "test-model"}.items():
        monkeypatch.setenv(name, value)
    real_client = httpx.AsyncClient
    def unexpected_network(request):
        raise AssertionError("Unit tests must not contact an embedding provider")
    monkeypatch.setattr(storage.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(unexpected_network), **kwargs))


def test_reuses_only_unchanged_source_windows(monkeypatch, configured):
    evidence = [{"path": "a.py", "excerpt": "unchanged"}, {"path": "b.py", "excerpt": "new window"}]
    conn = Connection([("a.py", "unchanged", json.dumps([0.1] * 384)), ("b.py", "old window", json.dumps([0.2] * 384))], ["b.py", "a.py"])

    async def connect():
        return conn

    async def vectors(client, base, key, model, question, missing):
        assert question == "database"
        assert missing == [evidence[1]]
        return [[0.3] * 384, [0.4] * 384]

    monkeypatch.setattr(storage, "connect", connect)
    monkeypatch.setattr(storage, "fetch_vectors", vectors)
    result, mode = asyncio.run(storage.semantic_rank("demo/repo", "sha", "database", evidence, return_status=True))
    assert mode == "vector" and result == [evidence[1], evidence[0]]
    assert len(conn.writes) == 1 and conn.writes[0][2:4] == ("b.py", "new window")


@pytest.mark.parametrize("invalid", [[0.0] * 384, [float("nan")] * 384, [True] * 384, [0.1] * 383])
def test_invalid_query_vectors_keep_lexical_evidence(monkeypatch, configured, invalid):
    evidence = [{"path": "a.py", "excerpt": "source"}]
    conn = Connection([], ["a.py"])

    async def connect():
        return conn

    async def vectors(*args):
        return [invalid, [0.2] * 384]

    monkeypatch.setattr(storage, "connect", connect)
    monkeypatch.setattr(storage, "fetch_vectors", vectors)
    result, mode = asyncio.run(storage.semantic_rank("demo/repo", "sha", "question", evidence, return_status=True))
    assert result == evidence and mode == "lexical" and not conn.writes


def test_slow_optional_reranking_has_a_total_deadline(monkeypatch, configured):
    evidence = [{"path": "a.py", "excerpt": "source"}]
    cancelled = []

    async def stalled(*args):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    monkeypatch.setattr(storage, "_semantic_rank", stalled)
    monkeypatch.setattr(storage, "SEMANTIC_TIMEOUT", 0.01)

    async def run():
        return await asyncio.wait_for(storage.semantic_rank("demo/repo", "sha", "question", evidence, return_status=True), 1)

    assert asyncio.run(run()) == (evidence, "lexical")
    assert cancelled == [True]


def test_incomplete_database_results_do_not_claim_vector_success(monkeypatch, configured):
    evidence = [{"path": "a.py", "excerpt": "source"}]
    conn = Connection([], [])

    async def connect():
        return conn

    async def vectors(*args):
        return [[0.1] * 384, [0.2] * 384]

    monkeypatch.setattr(storage, "connect", connect)
    monkeypatch.setattr(storage, "fetch_vectors", vectors)
    assert asyncio.run(storage.semantic_rank("demo/repo", "sha", "question", evidence, return_status=True)) == (evidence, "lexical")


def test_concurrent_source_window_change_does_not_claim_vector_success(monkeypatch, configured):
    evidence = [{"path": "a.py", "excerpt": "original window"}]
    conn = Connection([("a.py", "original window", json.dumps([0.1] * 384))], ["a.py"])
    conn.concurrent_content["a.py"] = "another request's source window"

    async def connect():
        return conn

    async def vectors(client, base, key, model, question, missing):
        assert missing == []
        return [[0.2] * 384]

    monkeypatch.setattr(storage, "connect", connect)
    monkeypatch.setattr(storage, "fetch_vectors", vectors)
    assert asyncio.run(storage.semantic_rank("demo/repo", "sha", "question", evidence, return_status=True)) == (evidence, "lexical")


@pytest.mark.parametrize("operation,expected", [("cached", None), ("save", None), ("status", "unavailable")])
def test_optional_database_operations_have_deadlines(monkeypatch, configured, operation, expected):
    async def stalled():
        await asyncio.Event().wait()

    monkeypatch.setattr(storage, "connect", stalled)
    monkeypatch.setattr(storage, "DATABASE_TIMEOUT", 0.01)

    async def run():
        args = {"cached": ("demo/repo",), "save": ("demo/repo", {}), "status": ()}[operation]
        return await asyncio.wait_for(getattr(storage, operation)(*args), 1)

    assert asyncio.run(run()) == expected
