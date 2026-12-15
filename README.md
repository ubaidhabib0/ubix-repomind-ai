# UBIX RepoMind AI

Explore a public GitHub repository, understand its structure, and ask questions with links to the source code behind the answer.

**[Open RepoMind AI](https://ubix-repomind-ai.vercel.app)** · **[Ubaid's portfolio](https://ubaid-habib.vercel.app/#repomind)** · **[API documentation](https://ubix-repomind-ai.onrender.com/docs)**

Built by Ubaid Habib under **UBIX — Unified Business Integration eXpress**.

## What it does

- Analyzes repository metadata, languages by file count, manifest-based technology signals, and top-level folders.
- Provides searchable file paths and links pinned to the analyzed Git commit.
- Answers codebase questions using a bounded selection of source excerpts, with optional AI generation.
- Supports GitHub OAuth sign-in and sign-out without retaining GitHub user access tokens.
- Caches repository summaries in PostgreSQL and optionally reranks retrieved excerpts with real pgvector cosine-distance queries.
- Clearly labels source-only results when an AI or embedding provider is unavailable.

This is a public-repository developer tool. It does not execute repository code, index entire repositories semantically, or generate a dependency graph.

## Stack and request flow

| Component | Implementation |
| --- | --- |
| Main dashboard | Next.js, React, TypeScript |
| API and standalone dashboard | FastAPI, Python, plain JavaScript |
| Repository data | GitHub REST API |
| Database | PostgreSQL with pgvector, psycopg 3 |
| Generation | OpenAI-compatible chat endpoint |
| Embeddings | Native Gemini embeddings or a compatible 384-dimensional endpoint |
| Identity | GitHub OAuth and signed, HTTP-only cookies |
| Deployment | Vercel frontend and Render Docker backend |

1. The API validates a public GitHub repository and resolves its default branch to a commit.
2. Short-lived bounded caches reuse repository inventories and source blobs. Concurrent cache misses share the same upstream work.
3. Question terms and related implementation concepts select candidate files. Relevant windows are extracted from their source.
4. When embeddings and PostgreSQL are available, the API embeds the question and missing source windows, then reranks the selected candidates with pgvector.
5. The model receives the current question and explicitly untrusted source evidence. If generation fails, the response contains the retrieved evidence and a specific failure notice.

The database cache stores summaries for five minutes. Source vectors are reusable only when their model, commit, path, and excerpt match. Vector reranking has a total deadline and falls back to lexical ranking if it fails or another request changes the source window.

## Reliability in v0.5

- GitHub requests use an existing read-only token when configured, otherwise existing OAuth app credentials for public data, otherwise anonymous access. Credentials stay on the backend.
- Rate-limit responses respect GitHub's retry/reset information. Access-denied responses are reported separately.
- Analysis and chat have separate concurrency capacity, so slow generation does not occupy analysis slots.
- Signed-in users cannot submit overlapping requests to the same endpoint. Per-user and global minute budgets remain enforced.
- The dashboard prevents duplicate submissions, preserves the question associated with an answer, and shows a retry countdown.
- Optional embedding work and AI generation have bounded deadlines; transient generation failures get a limited retry.
- A response reports vector reranking only after a successful database similarity query.

These measures reduce avoidable failures; they cannot guarantee availability or accuracy of external GitHub and AI services. Limits are per process, suitable for this single-worker public demo. Multiple workers or instances need a shared quota store.

GitHub documents OAuth app authentication for public data in its [REST rate-limit guide](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api#primary-rate-limit-for-oauth-apps).

## Run locally

Use Python 3.12 and Node.js 22 or newer.

### Backend

On Linux or macOS:

~~~sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -m uvicorn app.main:app --reload
~~~

On Windows PowerShell:

~~~powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
~~~

Open http://127.0.0.1:8000 for the standalone dashboard or http://127.0.0.1:8000/docs for the API documentation.

### Next.js dashboard

~~~sh
cd frontend
npm ci
npm run dev
~~~

Open http://localhost:3000. The development proxy defaults to the backend on port 8000. Set `BACKEND_URL` to the backend origin when building for a separate deployment.

## Optional integrations

Configure credentials in your local ignored environment file or hosting dashboard. The application reads these values; it does not generate API keys.

| Integration | Backend variables |
| --- | --- |
| AI generation | `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL` |
| PostgreSQL | `DATABASE_URL` |
| Embeddings | `EMBEDDING_BASE_URL`, `EMBEDDING_API_KEY`, `EMBEDDING_MODEL` |
| GitHub identity | `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_CALLBACK_URL`, `SESSION_SECRET` |
| Require sign-in for chat | `REQUIRE_AUTH_FOR_CHAT=1` |
| Optional GitHub API credential | `GITHUB_TOKEN` |

For PostgreSQL, apply `database/schema.sql` to a database with the pgvector extension. Use SSL for hosted database connections.

For OAuth, use the canonical frontend's HTTPS callback ending in `/api/auth/callback`. The session secret must contain at least 32 characters. Start sign-in on the same frontend origin as the callback; the standalone Render page links to the canonical app for authentication.

The native Gemini embedding integration supports `gemini-embedding-001`, retrieval task types, and a 384-component prefix for cosine comparison. Other embedding providers must return 384-dimensional vectors.

Selected public source excerpts and questions are sent to the configured providers. Excerpts and vectors are stored in PostgreSQL when vector search is configured. Keep all keys server-side and out of Git.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Fast application health response |
| GET | `/api/status` | Database status, configuration flags, version, GitHub auth mode |
| POST | `/api/analyze` | Analyze `{"repository":"owner/repo"}` |
| POST | `/api/chat` | Answer `{"repository":"owner/repo","question":"..."}` |
| GET | `/api/auth/me` | Current signed-in identity |
| GET | `/api/auth/login` | Start GitHub OAuth |
| POST | `/api/auth/logout` | Clear the session |

A configured flag indicates that values are present, not that a provider request has succeeded. Chat responses distinguish AI output from source excerpts and successful vector reranking from lexical retrieval.

## Validation

~~~sh
pip install -r requirements-dev.txt
python -m pytest -q
node --check app/static/app.js
cd frontend
npm ci
npm run typecheck
npm run build
~~~

GitHub Actions runs backend tests, standalone JavaScript syntax checks, TypeScript checking, and a Next.js production build. Regression tests cover GitHub errors, cache reuse, source selection, provider failures, quota fairness, and vector-cache consistency. Mocked provider tests supplement live smoke checks; they do not prove future provider availability.

## Practical limits

Only public repositories are supported. GitHub can return truncated trees, and the explorer shows the first 400 paths. Large files, dependency/build directories, and common secret-file names are excluded from retrieval. A small set of candidates is reranked rather than the whole repository. Source excerpts can omit important context, so follow citations to verify AI answers.

The Render free service can sleep between visits. The canonical app is https://ubix-repomind-ai.vercel.app; the backend is https://ubix-repomind-ai.onrender.com.
