"""Optional PostgreSQL cache and bounded semantic reranking."""
import os
import asyncio
import json
import logging
import math
import httpx
import psycopg
from psycopg.types.json import Jsonb
log = logging.getLogger(__name__)
SEMANTIC_TIMEOUT = 12
DATABASE_TIMEOUT = 5

async def connect():
    url = os.getenv("DATABASE_URL")
    return await psycopg.AsyncConnection.connect(url, connect_timeout=5) if url else None

async def cached(repo):
    try:
        async with asyncio.timeout(DATABASE_TIMEOUT):
            conn = await connect()
            if conn is None: return None
            async with conn:
                cur = await conn.execute("SELECT payload FROM repo_analysis WHERE repository=%s AND fetched_at>now()-interval '5 minutes'", (repo.lower(),))
                row = await cur.fetchone()
                return row[0] if row else None
    except (psycopg.Error, TimeoutError):
        log.warning("Database cache unavailable")
        return None

async def save(repo, payload):
    try:
        async with asyncio.timeout(DATABASE_TIMEOUT):
            conn = await connect()
            if conn is None: return
            async with conn:
                await conn.execute("INSERT INTO repo_analysis(repository,payload) VALUES (%s,%s) ON CONFLICT(repository) DO UPDATE SET payload=excluded.payload,fetched_at=now()", (repo.lower(),Jsonb(payload)))
    except (psycopg.Error, TimeoutError):
        log.warning("Database cache write unavailable")

async def fetch_vectors(client, base, key, model, question, evidence):
    texts = [question] + [e["excerpt"] for e in evidence]
    if base.rstrip("/") in (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "https://generativelanguage.googleapis.com/v1beta",
    ):
        # Native Gemini API supports explicit dimensionality and retrieval task types.
        if model != "gemini-embedding-001":
            raise ValueError("Unsupported native embedding model")
        resource = "models/" + model
        requests = [
            {"model": resource, "content": {"parts": [{"text": text.encode("utf-8")[:1500].decode("utf-8", errors="ignore") or " "}]},
             "taskType": "RETRIEVAL_QUERY" if i == 0 else "RETRIEVAL_DOCUMENT"}
            for i, text in enumerate(texts)
        ]
        response = await client.post(
            "https://generativelanguage.googleapis.com/v1beta/" + resource + ":batchEmbedContents",
            headers={"x-goog-api-key": key}, json={"requests": requests})
        response.raise_for_status()
        # Matryoshka embeddings support prefix reduction; pgvector uses cosine distance.
        raw = [item["values"] for item in response.json()["embeddings"]]
        if any(len(vector) < 384 for vector in raw):
            raise ValueError("Embedding dimension too small")
        return [vector[:384] for vector in raw]
    response = await client.post(base.rstrip("/") + "/embeddings",
        headers={"Authorization": "Bearer " + key},
        json={"model": model, "input": texts, "dimensions": 384})
    response.raise_for_status()
    return [item["embedding"] for item in sorted(response.json()["data"], key=lambda x: x["index"])]

def valid_vector(vector):
    return (
        isinstance(vector, (list, tuple)) and len(vector) == 384
        and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in vector)
        and any(x != 0 for x in vector)
    )


async def _semantic_rank(repo, sha, question, evidence, model, base, key):
    conn = await connect()
    if conn is None:
        return evidence, "lexical"
    async with conn:
        await conn.execute("SET LOCAL statement_timeout = '3s'")
        paths = [e["path"] for e in evidence]
        cur = await conn.execute(
            "SELECT path,content,embedding::text FROM source_chunks "
            "WHERE repository=%s AND commit_sha=%s AND embedding_model=%s AND chunk_index=0 AND path=ANY(%s)",
            (repo.lower(), sha, model, paths),
        )
        stored = {}
        for path, content, raw in await cur.fetchall():
            try:
                vector = json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError):
                continue
            if valid_vector(vector):
                stored[path] = (content, vector)
        # A source window can change with the question, even at the same commit.
        missing = [e for e in evidence if e["path"] not in stored or stored[e["path"]][0] != e["excerpt"]]
        async with httpx.AsyncClient(timeout=httpx.Timeout(8, connect=3), follow_redirects=False) as client:
            vectors = await fetch_vectors(client, base, key, model, question, missing)
        if len(vectors) != len(missing) + 1 or not all(valid_vector(v) for v in vectors):
            raise ValueError("Invalid embedding response")
        for e, vector in zip(missing, vectors[1:]):
            await conn.execute(
                "INSERT INTO source_chunks(repository,commit_sha,path,chunk_index,content,embedding_model,embedding) "
                "VALUES (%s,%s,%s,0,%s,%s,%s::vector) "
                "ON CONFLICT(repository,commit_sha,path,chunk_index,embedding_model) "
                "DO UPDATE SET content=excluded.content,embedding=excluded.embedding",
                (repo.lower(), sha, e["path"], e["excerpt"], model, json.dumps(vector)),
            )
        cur = await conn.execute(
            "SELECT path,content FROM source_chunks WHERE repository=%s AND commit_sha=%s AND embedding_model=%s "
            "AND chunk_index=0 AND path=ANY(%s) ORDER BY embedding <=> %s::vector",
            (repo.lower(), sha, model, paths, json.dumps(vectors[0])),
        )
        rows = await cur.fetchall()
        expected = {e["path"]: e["excerpt"] for e in evidence}
        if any(expected.get(path) != content for path, content in rows):
            raise ValueError("Source windows changed during vector search")
        order = {row[0]: i for i, row in enumerate(rows)}
        if set(order) != set(paths):
            raise ValueError("Incomplete vector search result")
    return sorted(evidence, key=lambda e: order[e["path"]]), "vector"


async def semantic_rank(repo, sha, question, evidence, *, return_status=False):
    model = os.getenv("EMBEDDING_MODEL")
    base = os.getenv("EMBEDDING_BASE_URL")
    key = os.getenv("EMBEDDING_API_KEY")
    result = (evidence, "lexical")
    if model and base and key and os.getenv("DATABASE_URL") and evidence:
        try:
            # Optional reranking must not consume the whole chat response budget.
            async with asyncio.timeout(SEMANTIC_TIMEOUT):
                result = await _semantic_rank(repo, sha, question, evidence, model, base, key)
        except httpx.HTTPStatusError as exc:
            log.warning("Embedding provider HTTP %s; using lexical ranking", exc.response.status_code)
        except (TimeoutError, psycopg.Error, httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            log.warning("Semantic reranking unavailable; using lexical ranking")
    return result if return_status else result[0]

async def status():
    if not os.getenv("DATABASE_URL"): return "not_configured"
    try:
        async with asyncio.timeout(DATABASE_TIMEOUT):
            conn=await connect()
            async with conn:
                cur=await conn.execute("SELECT to_regclass('public.repo_analysis') IS NOT NULL AND to_regclass('public.source_chunks') IS NOT NULL")
                return "connected" if (await cur.fetchone())[0] else "schema_missing"
    except (psycopg.Error, TimeoutError):
        return "unavailable"
