<div align="center">

# BrainBridge

**AI-assisted organizational knowledge capture, verification, continuity risk tracking, and handover platform.**

*"People leave. Knowledge shouldn't."*

[![Live App](https://img.shields.io/badge/Live%20App-Vercel-000000?style=for-the-badge&logo=vercel&logoColor=white)](https://brainbridge-nu.vercel.app)
[![API Health](https://img.shields.io/badge/API%20Health-Render-46E3B7?style=for-the-badge&logo=render&logoColor=black)](https://brainbridge-drkv.onrender.com/api/healthz)
[![Database](https://img.shields.io/badge/Database-Neon%20pgvector-00E599?style=for-the-badge&logo=postgresql&logoColor=black)](https://console.neon.tech/)
[![Next.js](https://img.shields.io/badge/Next.js-15.5-000000?style=flat-square&logo=nextdotjs)](apps/web/package.json)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white)](apps/api/requirements.txt)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%2B%20pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)](apps/api/app/schema.sql)

[Live Login](https://brainbridge-nu.vercel.app/login) · [API Health Check](https://brainbridge-drkv.onrender.com/api/healthz) · [Proxied Health Check](https://brainbridge-nu.vercel.app/api/healthz) · [Demo Walkthrough](docs/DEMO.md) · [Deployment Guide](docs/DEPLOYMENT.md)

</div>

---

## Table of Contents

- [Live Deployment](#live-deployment)
- [Architecture](#architecture)
- [Key Capabilities](#key-capabilities)
- [Repository Layout](#repository-layout)
- [Quick Start (Local Development)](#quick-start-local-development)
- [Environment Configuration](#environment-configuration)
- [Production Deployment (Vercel + Render + Neon)](#production-deployment-vercel--render--neon)
- [Testing & Verification](#testing--verification)
- [Documentation Index](#documentation-index)

---

## Live Deployment

| Component | Platform | Live Endpoint | Role |
| --- | --- | --- | --- |
| **Web Frontend** | Vercel (`apps/web`) | [`https://brainbridge-nu.vercel.app`](https://brainbridge-nu.vercel.app) | Next.js 15 UI & authenticated `/api/*` reverse proxy |
| **Login Portal** | Vercel (`apps/web`) | [`https://brainbridge-nu.vercel.app/login`](https://brainbridge-nu.vercel.app/login) | Email/password sign-in & workspace onboarding |
| **Backend API** | Render (`apps/api`) | [`https://brainbridge-drkv.onrender.com`](https://brainbridge-drkv.onrender.com/api/healthz) | FastAPI REST service, retrieval & DB initialization |
| **Database** | Neon (`neondb`) | Singapore PostgreSQL + `pgvector` | Multi-tenant relational store, `BYTEA` files & `vector(256)` HNSW index |

> **Security note:** Browsers only communicate with the Next.js frontend. Direct requests to sign-in or sign-up routes on the FastAPI backend without a valid `x-bb-visitor` HMAC signature (`PROXY_SECRET`) are rejected with HTTP `403`.

---

## Architecture

```mermaid
flowchart LR
    U["Browser (Next.js 15 + React 19)"] -->|"HTTPS + HttpOnly Cookie"| W["Vercel Frontend (apps/web)"]
    W -->|"/api/* rewrite + signed x-bb-visitor"| A["Render FastAPI API (apps/api)"]
    A -->|"psycopg3 + pgvector"| DB[("Neon PostgreSQL (neondb)")]
    A -.->|"Optional LLM (with fallback)"| AI["Gemini / Groq + bb-rules-engine v1.0"]
    A -.->|"Optional Email"| SMTP["SMTP Delivery"]
```

- **Zero separate worker or Redis required:** Schema setup runs atomically on startup (`pg_advisory_xact_lock`), documents are chunked and indexed in PostgreSQL (`vector(256)` + HNSW cosine index), and overdue knowledge reviews are computed cleanly on read.
- **Deterministic resilience:** If `GEMINI_API_KEY` and `GROQ_API_KEY` are unset or an external LLM call fails, interviews and grounded retrieval seamlessly fall back to `bb-rules-engine v1.0`.

---

## Key Capabilities

- **Voice & Typed AI Interviews (`/interview`):** Adaptive gap-tracking interviews (Web Speech API voice-to-text or typed answers) that automatically synthesize structured handover packages (steps, exceptions, contacts, tools, readiness gaps, and transcripts).
- **Peer Verification & Versioning (`/knowledge`, `/review`):** Structured Draft → Review → Verified lifecycle with immutable version history; enforces separation of duties so authors cannot self-approve their own items.
- **Permission-Aware Hybrid Assistant (`/assistant`):** Combines lexical search with `pgvector` cosine similarity (`256d`), prioritizes verified knowledge over unverified document chunks with inline citations, and strictly excludes `Restricted` records from external LLM prompts.
- **Continuity Risk Engine (`/risk`, `/dashboard`):** Quantifies single-point-of-failure knowledge concentration, missing backups/successors, documentation gaps, and staleness across critical areas.
- **Successor Transfer Plans & Handovers (`/transfers`, `/handover`):** Milestone checklists with evidence tracking, reviewer sign-off, and exportable handover documents (`.pdf` / `.docx`).
- **Tenant Isolation & Hardened Auth (`/admin`, `/account`):** Multi-tenant `organization_id` scoping on every table and query, `scrypt` password hashing, signed `HttpOnly` sessions with server-side revocation (`revoked_sessions`), HMAC-signed proxy visitor headers, and replay-protected rate limiting (`login_attempts`).

<details>
<summary><strong>Explore Backend Routers & Frontend Routes</strong></summary>

#### Backend API Modules (`apps/api/app/routers/`)
- `auth.py` — sign-in, sign-out, session check, device tokens
- `signup.py` — self-service workspace creation & email token verification
- `account.py` — profile updates, password changes, password reset links
- `org.py` — organization administration, member roles, invitations, demo reset
- `knowledge.py` — knowledge items, versions, verification workflow
- `interviews.py` — interactive interview sessions, turns, synthesis
- `documents.py` — PDF/text upload (`BYTEA` storage), chunking, linking, download
- `assistant.py` — hybrid retrieval (`pgvector` + lexical) and grounded answers
- `risk.py` — organizational continuity risk scoring & drilldowns
- `transfers.py` — expertise transfer plans & successor task evidence
- `dashboard.py` — overview metrics, navigation summaries, audit timeline
- `handover.py` — structured handover export summaries

#### Frontend Pages (`apps/web/src/app/`)
- `/` Dashboard · `/knowledge` Repository · `/interview` AI Interviews · `/documents` Document Library · `/review` Review Queue · `/risk` Risk Radar · `/transfers` Transfer Plans · `/assistant` Grounded Assistant · `/handover` Handover Packs · `/admin` Administration · `/account` Account Settings · `/login`, `/signup`, `/join`, `/verify`, `/forgot`, `/reset`

</details>

---

## Repository Layout

```text
apps/api/              FastAPI backend, schema (app/schema.sql), seed/manage CLIs & ASGI entrypoint (index.py)
apps/web/              Next.js 15 + React 19 + TypeScript frontend and /api/* proxy middleware
database/              Database architecture notes and unused future design drafts (do not apply manually)
docs/                  LOCAL_SETUP.md, DEPLOYMENT.md, and DEMO.md
infrastructure/        Container and deployment infrastructure files
tests/                 Python security/product tests, Node E2E/proxy tests, and Playwright browser suites
docker-compose.yml     Optional local PostgreSQL 16 + pgvector container
.env.example           Complete documented environment template
requirements.txt       References pinned API runtime dependencies in apps/api/requirements.txt
```

---

## Quick Start (Local Development)

**Prerequisites:** Python **3.12**, Node.js **22+**, and optionally PostgreSQL 16+ with `pgvector` *(if `DATABASE_URL` is omitted locally, FastAPI automatically starts an embedded PostgreSQL instance in `apps/api/.pgdata` and saves emails as `.txt` files in `apps/api/.outbox/`)*.

### 1. Install Dependencies

<details open>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r apps/api/requirements-dev.txt

cd apps/web
npm ci
cd ../..
```

</details>

<details>
<summary><strong>macOS / Linux / Git Bash</strong></summary>

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements-dev.txt

cd apps/web
npm ci
cd ../..
```

</details>

*(For slim runtime/production Python packages without dev/test tooling, use `pip install -r apps/api/requirements.txt`.)*

### 2. Run Backend & Frontend (Two Terminals)

**Terminal 1 — FastAPI Backend (`http://127.0.0.1:8000`):**

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
cd apps\api
uvicorn index:app --port 8000 --reload
```

```bash
# macOS / Linux / Git Bash
source .venv/bin/activate
cd apps/api && uvicorn index:app --port 8000 --reload
```

**Terminal 2 — Next.js Frontend (`http://localhost:3000`):**

```bash
cd apps/web
npm run dev
```

- Web app: [`http://localhost:3000`](http://localhost:3000)
- API health: [`http://127.0.0.1:8000/api/healthz`](http://127.0.0.1:8000/api/healthz)
- Swagger docs (local dev only): [`http://127.0.0.1:8000/api/docs`](http://127.0.0.1:8000/api/docs)

### 3. Connect Your Own Local PostgreSQL (Optional)

FastAPI reads process environment variables (`os.environ`), not `.env` files automatically. Set `DATABASE_URL` in the API terminal before starting `uvicorn` (or start Docker with `docker compose up -d`):

```powershell
# Windows PowerShell example
$env:DATABASE_URL = "postgresql://<user>:<password>@127.0.0.1:5432/brainbridge"
cd apps\api
..\..\.venv\Scripts\uvicorn.exe index:app --port 8000 --reload
```

### 4. Local Production Build (Faster Route Transitions)

```powershell
# Windows PowerShell (set matching PROXY_SECRET in both API and Web terminals)
$env:BACKEND_URL = "http://127.0.0.1:8000"
$env:PROXY_SECRET = "replace-with-at-least-32-random-characters"
cd apps\web
npm run build
npm start
```

> **Interactive demo guide:** See [docs/DEMO.md](docs/DEMO.md) for seeded demo roles, workspace reset instructions, and a 5-minute product walkthrough.

---

## Environment Configuration

See [`.env.example`](.env.example) for the complete template. Never commit `.env`, `.env.local`, database dumps, or API keys.

<details>
<summary><strong>Required & Optional Environment Variables</strong></summary>

| Variable | Service | Required in Prod | Purpose |
| --- | --- | :---: | --- |
| `DATABASE_URL` (or `POSTGRES_URL`) | API | Yes | PostgreSQL connection string with `pgvector` enabled |
| `NODE_ENV` | API & Web | Yes | Set `production` on hosted deployments |
| `AUTH_SECRET` | API | Yes | 32+ random char key (`openssl rand -hex 32`) for session signing & keyed hashes |
| `PROXY_SECRET` | API & Web | Yes | Exact same 32+ random char key shared between frontend proxy & FastAPI |
| `BACKEND_URL` | Web | Yes | Public or internal base URL of the FastAPI backend |
| `APP_URL` | API | Email | Public `https://` website URL used inside confirmation/invite/reset emails |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` | API | Email | SMTP delivery settings (ports `587`/`465` for hosted deployments) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | API | No | Primary LLM provider (`gemini-3.5-flash-lite` default) |
| `GROQ_API_KEY`, `GROQ_MODEL` | API | No | Secondary LLM fallback (`llama-3.3-70b-versatile` default) |
| `DEMO_DATA` | API | No | Set `1` to seed demo workspaces in production; `0` to skip seeding locally |

</details>

---

## Production Deployment (Vercel + Render + Neon)

BrainBridge runs cleanly with **Neon PostgreSQL (`pgvector`)**, **Render** (FastAPI backend), and **Vercel** (Next.js frontend) — or as two Vercel projects. Keep the API service and Neon database in the **same cloud region** for low latency.

1. **Neon Database:** Create a PostgreSQL database with the `vector` (`pgvector`) extension enabled in `public`. Do **not** run SQL from `database/migrations/` — FastAPI automatically initializes all 21 tables and indexes from [`apps/api/app/schema.sql`](apps/api/app/schema.sql) on startup using `pg_advisory_xact_lock`.
2. **Render Web Service (`apps/api`):**
   - **Root Directory:** `apps/api`
   - **Build Command:** `pip install -r requirements.txt uvicorn` *(since `apps/api/requirements.txt` omits `uvicorn` for Vercel runtimes)*
   - **Start Command:** `uvicorn index:app --host 0.0.0.0 --port $PORT`
   - Set `DATABASE_URL`, `NODE_ENV=production`, `AUTH_SECRET`, `PROXY_SECRET`, optional `APP_URL` / `SMTP_*`, and optional `GEMINI_API_KEY` / `GROQ_API_KEY`.
3. **Vercel Website Project (`apps/web`):**
   - **Root Directory:** `apps/web`
   - Set `BACKEND_URL` to your Render service URL and `PROXY_SECRET` to the **exact same** secret configured on Render.
4. **First Admin Without SMTP (CLI):**
   ```bash
   cd apps/api && python -m app.manage create-workspace --organization "Your Company" --name "Your Name" --email you@company.com
   ```

Full checklist and backup/restore notes: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and [database/README.md](database/README.md).

---

## Testing & Verification

<details>
<summary><strong>Run Backend, Frontend, Security & Browser Suites</strong></summary>

```bash
# 1. Python security & product tests (uses isolated temporary databases)
python -m pytest tests/product tests/security

# 2. Frontend TypeScript check & production build
cd apps/web && npm run typecheck
BACKEND_URL=http://127.0.0.1:8000 PROXY_SECRET=0123456789abcdef0123456789abcdef npm run build

# 3. Node E2E API & security routing tests
node --test tests/security/backend-url.test.mjs
BASE_URL=http://127.0.0.1:8000 node --test tests/e2e/e2e-api.test.mjs
BASE_URL=http://127.0.0.1:8000 node --test tests/security/restricted-titles.test.mjs
node --test tests/security/login-proxy.test.mjs

# 4. Playwright browser navigation & journey tests (install Chromium once)
pip install playwright && python -m playwright install chromium
BASE_URL=http://127.0.0.1:3000 python -m pytest tests/browser/test_navigation.py
python -m pytest tests/browser/test_journeys.py
```

See [tests/README.md](tests/README.md) for `ROUTING_TEST=1` and multi-process test flags.

</details>

---

## Documentation Index

| Document | Description |
| --- | --- |
| [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) | Detailed local development environment & troubleshooting |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Production deployment checklist, limits, previews & backups |
| [docs/DEMO.md](docs/DEMO.md) | 5-minute interactive demo script & seeded workspace roles |
| [database/README.md](database/README.md) | Schema lifecycle (`schema.sql`), backups & zero-downtime upgrades |
| [tests/README.md](tests/README.md) | Full automated test harness guide (Python, Node & Playwright) |
