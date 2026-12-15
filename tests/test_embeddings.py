import asyncio
import json
import httpx
from app.storage import fetch_vectors

def test_native_gemini_batch():
    def handler(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.path == "/v1beta/models/gemini-embedding-001:batchEmbedContents"
        assert request.headers["x-goog-api-key"] == "test"
        items = json.loads(request.content)["requests"]
        assert [i["taskType"] for i in items] == ["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT"]
        assert all("outputDimensionality" not in i for i in items)
        assert items[1]["content"]["parts"][0]["text"] == "source"
        return httpx.Response(200, json={"embeddings": [{"values": [0.1]*3072}, {"values": [0.2]*3072}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            vectors = await fetch_vectors(client, "https://generativelanguage.googleapis.com/v1beta/openai/", "test", "gemini-embedding-001", "question", [{"excerpt": "source"}])
            assert len(vectors) == 2 and all(len(v) == 384 for v in vectors)
    asyncio.run(run())

def test_openai_compatible_batch():
    def handler(request):
        assert request.url.path == "/v1/embeddings"
        assert json.loads(request.content)["dimensions"] == 384
        return httpx.Response(200,json={"data":[{"index":1,"embedding":[0.2]*384},{"index":0,"embedding":[0.1]*384}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            vectors = await fetch_vectors(client, "https://example.com/v1", "test", "model", "question", [{"excerpt":"source"}])
            assert vectors[0][0] == 0.1 and vectors[1][0] == 0.2
    asyncio.run(run())
