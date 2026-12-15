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
Mocked backend tests are not live integration tests. The Next.js build has not been verified locally due to registry access restrictions. The folder map is not a dependency graph, retrieval is lexical rather than vector-based, and file trees can be truncated. Only 400 paths are displayed. AI output needs source verification. No repository code is executed. Public hosting requires request quotas, authentication and abuse prevention. PostgreSQL caching and optional pgvector reranking are implemented; optional GitHub OAuth is implemented and requires configuration.

## Database (v0.3)
Set DATABASE_URL to a PostgreSQL connection URL with SSL enabled, then apply `database/schema.sql`. Repository summaries cache for five minutes. Optional EMBEDDING_BASE_URL, EMBEDDING_API_KEY and EMBEDDING_MODEL configure a provider supporting 384-dimensional embeddings. Only the five lexically selected excerpts are reranked; this is not full-repository semantic indexing. Source excerpts are sent to the embedding provider and stored in the database. Keep credentials server-side. Without configuration the app falls back to live GitHub and lexical search.

## Authentication and public demo (v0.4)
The app supports optional GitHub sign-in without storing provider tokens. Register a GitHub OAuth App with the canonical HTTPS callback `/api/auth/callback` on your chosen public frontend origin. Set GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET, GITHUB_CALLBACK_URL and a random SESSION_SECRET of at least 32 characters **on the backend only**. Keep the callback host consistent with the frontend where sign-in starts. Set REQUIRE_AUTH_FOR_CHAT=1 before enabling a billable AI provider. OAuth protects chat only when that flag is set. The Next.js dashboard includes sign-in and sign-out. The standalone dashboard remains a guest interface.
The demo guard enforces a global per-process limit of 30 analyze/chat requests per minute, three concurrent requests, 8 KiB body limit, and cross-site browser request rejection. It is not a distributed abuse-prevention system; production deployments need a shared quota store, monitoring and additional testing. `/api/status` reports integration states without disclosing credentials.

## Deployment
Backend: https://ubix-repomind-ai.onrender.com (free service can sleep). Frontend: set BACKEND_URL to the backend origin when deploying the frontend folder on Vercel. Do not commit secrets. Use the hosting dashboard to configure DATABASE_URL, AI and OAuth values.
