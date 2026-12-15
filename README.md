# UBIX RepoMind AI

Understand any codebase. Build without boundaries.

A local-first developer intelligence MVP for public GitHub repositories. FastAPI powers a standalone dashboard and a Next.js / TypeScript dashboard.

## Features
- Repository metadata, language counts by file extension, technology markers and folder maps.
- Searchable file paths and commit-pinned links.
- Path-based retrieval of up to five small source files; optional OpenAI-compatible AI with transparent source-search fallback.
- API docs, Dockerfile, tests and continuous integration.

## Run locally
Use Python 3.12. On Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

On Linux/macOS:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 and try pallets/flask. API docs: /docs.

## Next.js dashboard
With the backend running and Node.js 22 installed:

```sh
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. For separate deployments, set BACKEND_URL to the backend origin before building.

## Enable AI (optional)
Set AI_BASE_URL (including /v1 if required), AI_API_KEY and AI_MODEL in .env. Restart the backend. Questions and selected public source excerpts are sent to the chosen provider; charges and provider terms may apply. Never commit secrets. An optional read-only GITHUB_TOKEN raises GitHub rate limits. Only public repositories are supported.

## Architecture

```mermaid
flowchart LR
  A[Next.js or standalone dashboard] --> B[FastAPI]
  B --> C[GitHub REST API]
  C --> D[Metadata and file tree]
  D --> E[Folder map and file ranking]
  E --> F[Selected source excerpts]
  F --> G[Optional AI provider]
  F --> H[Source search fallback]
  G --> A
  H --> A
```

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest -q
node --check app/static/app.js
cd frontend
npm install
npm run typecheck
npm run build
```

## Limitations
Mocked backend tests are not live integration tests. The Next.js build has not been verified locally due to registry access restrictions. The folder map is not a dependency graph, retrieval is lexical rather than vector-based, and file trees can be truncated. Only 400 paths are displayed. AI output needs source verification. No repository code is executed. Public hosting requires request quotas, authentication and abuse prevention. PostgreSQL caching and optional pgvector reranking are implemented; OAuth remains planned.

## Database (v0.3)
Set DATABASE_URL to a PostgreSQL connection URL with SSL enabled, then apply `database/schema.sql`. Repository summaries cache for five minutes. Optional EMBEDDING_BASE_URL, EMBEDDING_API_KEY and EMBEDDING_MODEL configure a provider supporting 384-dimensional embeddings. Only the five lexically selected excerpts are reranked; this is not full-repository semantic indexing. Source excerpts are sent to the embedding provider and stored in the database. Keep credentials server-side. Without configuration the app falls back to live GitHub and lexical search.
