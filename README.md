# UBIX RepoMind AI

Understand any codebase. Build without boundaries.

Public GitHub repository analyzer with FastAPI, a standalone dashboard, and a Next.js dashboard. AI is optional; without a configured provider, the assistant returns source excerpts.

## Run locally

```sh
python -m venv .venv
# Activate the environment before installing dependencies
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. API docs: `/docs`.

For the Next.js dashboard, run `npm install` and `npm run dev` in `frontend` with Node 22, while the backend is running. Open http://localhost:3000.

Copy `.env.example` to `.env` to configure an optional GitHub token and OpenAI-compatible provider. Never commit secrets. Selected public source excerpts are sent to the configured AI provider.

## Validation

Run `pip install -r requirements-dev.txt` and `python -m pytest -q`. The tests mock GitHub. The Next.js build and live AI integration require separate verification. Folder maps are not dependency graphs; retrieval uses lexical file ranking. Public hosting requires rate limits, authentication and abuse prevention. PostgreSQL and OAuth are planned, not implemented.
