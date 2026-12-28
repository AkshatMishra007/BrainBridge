# BrainBridge

AI-assisted organizational knowledge capture, verification, risk tracking, and handover platform.

BrainBridge consists of a **Next.js 15** frontend (`apps/web`) and a **FastAPI** backend (`apps/api`) backed by **PostgreSQL with `pgvector`**. Browsers communicate only with the Next.js site, which proxies `/api/*` requests to FastAPI.

## Repository Layout

```text
apps/api/              FastAPI backend, PostgreSQL schema (schema.sql), seed data, and Vercel entrypoint
apps/web/              Next.js 15 + React 19 + TypeScript frontend (proxies /api/* to BACKEND_URL)
database/              Database notes and planned future migrations (not used by the active API)
docs/                  LOCAL_SETUP.md, DEPLOYMENT.md, and DEMO.md
infrastructure/        Docker and infrastructure config
tests/                 Python security/product tests, Node e2e/security tests, Playwright browser tests
docker-compose.yml     Optional local PostgreSQL 16 + pgvector container
.env.example           Environment variable template
requirements.txt       Points to pinned runtime dependencies in apps/api/requirements.txt
```

## Prerequisites

- **Python 3.12**
- **Node.js 22+** (with npm)
- **PostgreSQL 16+ with `pgvector`** — optional for local dev (the API automatically runs an embedded PostgreSQL via `pgserver` when `DATABASE_URL` is unset)

## Quick Start (Local Development)

Run from the repository root:

### 1. Install dependencies

```bash
python3.12 -m venv .venv
source .venv/bin/activate                 # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r apps/api/requirements-dev.txt

cd apps/web
npm ci
cd ../..
```

*(For runtime/production API dependencies only, use `pip install -r requirements.txt` or `pip install -r apps/api/requirements.txt`.)*

### 2. Run in two terminals

**Terminal 1 — FastAPI backend (port `8000`):**

```bash
source .venv/bin/activate                 # Windows PowerShell: .\.venv\Scripts\Activate.ps1
cd apps/api
uvicorn index:app --port 8000 --reload
```

**Terminal 2 — Next.js frontend (port `3000`):**

```bash
cd apps/web
npm run dev
```

Open <http://localhost:3000>.
API health check: <http://127.0.0.1:8000/api/healthz> · Interactive docs (dev only): <http://127.0.0.1:8000/api/docs>

- Without `DATABASE_URL`, the API starts an embedded PostgreSQL instance in `apps/api/.pgdata`, applies `apps/api/app/schema.sql`, and seeds demo data (`docs/DEMO.md`).
- Without SMTP settings, emails (signup confirmation, invitations, password resets) are written as text files under `apps/api/.outbox/`.
- Without `GEMINI_API_KEY` or `GROQ_API_KEY`, interviews and retrieval run cleanly on the built-in deterministic rule engine.

### Using Your Own Local PostgreSQL (or Docker)

The API reads real environment variables (`os.environ`), not `.env` files. Set `DATABASE_URL` before starting `uvicorn`:

**macOS / Linux / Git Bash:**
```bash
export DATABASE_URL="postgresql://<user>:<password>@127.0.0.1:5432/brainbridge"
cd apps/api && uvicorn index:app --port 8000 --reload
```

**Windows PowerShell:**
```powershell
$env:DATABASE_URL = "postgresql://<user>:<password>@127.0.0.1:5432/brainbridge"
cd apps\api
..\..\.venv\Scripts\uvicorn.exe index:app --port 8000 --reload
```

Or use the included Docker container:
```bash
docker compose up -d
```

*(Make sure the `pgvector` extension is installed and enabled in your PostgreSQL database.)*

## Local Production Build (Faster Navigation)

Next.js development mode compiles routes on first visit. For faster tab navigation locally:

**macOS / Linux / Git Bash:**
```bash
cd apps/web
export BACKEND_URL="http://127.0.0.1:8000"
export PROXY_SECRET="$(openssl rand -hex 32)"
npm run build && npm start
```

**Windows PowerShell:**
```powershell
cd apps\web
$env:BACKEND_URL = "http://127.0.0.1:8000"
$env:PROXY_SECRET = "replace-with-at-least-32-random-characters"
npm run build
npm start
```

Use the same `PROXY_SECRET` value in both the API and website terminals when testing in production mode. See [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) for more details.

## Environment Variables

See [.env.example](.env.example) for every supported variable. Key settings:

| Variable | Where | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | API | PostgreSQL connection string (`pgvector` required). Optional locally. |
| `AUTH_SECRET` | API | 32+ char secret for signing sessions (required in production). |
| `PROXY_SECRET` | API & Web | Shared 32+ char secret signing visitor IPs on auth routes (required in production). |
| `BACKEND_URL` | Web | URL of the FastAPI service (required for production build). |
| `APP_URL` | API | Public website URL used in email links. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` | API | SMTP email delivery (optional locally). |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | API | Optional LLM providers for interviews and AI-written assistant answers. |
| `DEMO_DATA` | API | Set `0` to start an empty DB locally, or `1` to seed demo workspaces in production. |

Never commit `.env`, `.env.local`, database dumps, or real API keys.

## Testing

```bash
# Backend security & product tests (uses temporary throwaway DBs)
python -m pytest tests

# Node E2E & security routing tests
node --test tests/security/backend-url.test.mjs
BASE_URL=http://127.0.0.1:8000 node --test tests/e2e/e2e-api.test.mjs
BASE_URL=http://127.0.0.1:8000 node --test tests/security/restricted-titles.test.mjs

# Browser tests (optional — install Playwright once in your venv)
pip install playwright && python -m playwright install chromium
BASE_URL=http://127.0.0.1:3000 python -m pytest tests/browser/test_navigation.py

# Frontend typecheck & production build
cd apps/web && npm run typecheck
BACKEND_URL=http://127.0.0.1:8000 PROXY_SECRET=0123456789abcdef0123456789abcdef npm run build
```

All suites are Windows-compatible (PowerShell / CRLF / ESM `file://` URL handling). See [tests/README.md](tests/README.md) for hosted-mode proxy tests (`login-proxy.test.mjs`), `ROUTING_TEST=1`, and empty-database browser journeys (`test_journeys.py`).

## Deployment (Vercel & Self-Hosted)

BrainBridge is designed to deploy as **two Vercel projects** plus a hosted PostgreSQL database with `pgvector` (e.g., Neon):

1. **API project:** Root Directory `apps/api` — set `DATABASE_URL`, `AUTH_SECRET`, `PROXY_SECRET`, `APP_URL`, and SMTP settings.
2. **Website project:** Root Directory `apps/web` — set `BACKEND_URL` (pointing to the API project) and the **exact same** `PROXY_SECRET`.

Place the API project and PostgreSQL database in the same region for lowest latency. Full checklist: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Documentation

- [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) — detailed local development and troubleshooting
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Vercel / self-hosted deployment and environment guide
- [docs/DEMO.md](docs/DEMO.md) — seeded demo workspaces and accounts
- [database/README.md](database/README.md) — schema management, backups, and upgrades
- [tests/README.md](tests/README.md) — running all test suites
