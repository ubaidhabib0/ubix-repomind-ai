"""Optional PostgreSQL cache and bounded semantic reranking."""
import os
import json
import logging
import math
import httpx
import psycopg
from psycopg.types.json import Jsonb
log = logging.getLogger(__name__)

async def connect():
    url = os.getenv("DATABASE_URL")
    return await psycopg.AsyncConnection.connect(url, connect_timeout=5) if url else None

async def cached(repo):
    try:
        conn = await connect()
        if conn is None: return None
        async with conn:
            cur = await conn.execute("SELECT payload FROM repo_analysis WHERE repository=%s AND fetched_at>now()-interval '5 minutes'", (repo.lower(),))
            row = await cur.fetchone()
            return row[0] if row else None
    except psycopg.Error:
        log.warning("Database cache unavailable")
        return None

async def save(repo, payload):
    try:
        conn = await connect()
        if conn is None: return
        async with conn:
            await conn.execute("INSERT INTO repo_analysis(repository,payload) VALUES (%s,%s) ON CONFLICT(repository) DO UPDATE SET payload=excluded.payload,fetched_at=now()", (repo.lower(),Jsonb(payload)))
    except psycopg.Error:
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

async def semantic_rank(repo, sha, question, evidence):
    # Optional provider must support 384-dimensional embeddings.
    model = os.getenv("EMBEDDING_MODEL")
    base = os.getenv("EMBEDDING_BASE_URL")
    key = os.getenv("EMBEDDING_API_KEY")
    if not (model and base and key and os.getenv("DATABASE_URL") and evidence): return evidence
    try:
        async with httpx.AsyncClient(timeout=20,follow_redirects=False) as client:
            vectors=await fetch_vectors(client, base, key, model, question, evidence)
        if len(vectors)!=len(evidence)+1 or any(len(v)!=384 or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in v) for v in vectors):
            log.warning("Embedding provider returned an invalid vector count or dimension")
            return evidence
        conn=await connect()
        async with conn:
            for e,v in zip(evidence,vectors[1:]):
                await conn.execute("INSERT INTO source_chunks(repository,commit_sha,path,chunk_index,content,embedding_model,embedding) VALUES (%s,%s,%s,0,%s,%s,%s::vector) ON CONFLICT(repository,commit_sha,path,chunk_index,embedding_model) DO UPDATE SET content=excluded.content,embedding=excluded.embedding",(repo.lower(),sha,e["path"],e["excerpt"],model,json.dumps(v)))
            cur=await conn.execute("SELECT path FROM source_chunks WHERE repository=%s AND commit_sha=%s AND embedding_model=%s AND path=ANY(%s) ORDER BY embedding <=> %s::vector",(repo.lower(),sha,model,[e["path"] for e in evidence],json.dumps(vectors[0])))
            order={row[0]:i for i,row in enumerate(await cur.fetchall())}
        return sorted(evidence,key=lambda e:order.get(e["path"],len(order)))
    except httpx.HTTPStatusError as exc:
        # Never log provider response bodies, request URLs, or credentials.
        log.warning("Embedding provider HTTP %s; using lexical ranking", exc.response.status_code)
        return evidence
    except (psycopg.Error,httpx.HTTPError,ValueError,KeyError,TypeError,IndexError):
        log.warning("Semantic reranking unavailable; using lexical ranking")
        return evidence

async def status():
    if not os.getenv("DATABASE_URL"): return "not_configured"
    try:
        conn=await connect()
        async with conn:
            cur=await conn.execute("SELECT to_regclass('public.repo_analysis') IS NOT NULL AND to_regclass('public.source_chunks') IS NOT NULL")
            return "connected" if (await cur.fetchone())[0] else "schema_missing"
    except psycopg.Error:
        return "unavailable"
