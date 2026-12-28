<div align="center">

<img src="apps/web/src/app/icon.svg" width="96" alt="BrainBridge logo">

# BrainBridge

### People leave. Knowledge shouldn’t.

Capture what experts know, have peers verify it, track single-point-of-failure risk, and prove successor readiness before key people move on.

[![Open the live app](https://img.shields.io/badge/Open_the_live_app-25836E?style=for-the-badge&logo=vercel&logoColor=white)](https://brainbridge-nu.vercel.app)
[![5-minute demo](https://img.shields.io/badge/5--minute_demo-1A2532?style=for-the-badge&logo=readme&logoColor=white)](docs/DEMO.md)
[![Run it locally](https://img.shields.io/badge/Run_it_locally-E8960F?style=for-the-badge&logo=gnubash&logoColor=white)](#quick-start)

![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?style=flat-square&logo=nextdotjs&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-20232A?style=flat-square&logo=react&logoColor=61DAFB)
![TypeScript 5](https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![PostgreSQL and pgvector](https://img.shields.io/badge/PostgreSQL_16%2B-pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)

[Screenshots](#product-screenshots) · [How it works](#how-brainbridge-works) · [Architecture](#product-architecture) · [AI & Retrieval](#ai-and-retrieval-implementation) · [Security](#security-and-permissions) · [Quick start](#quick-start) · [Deployment](#deployment) · [Tests](#testing)

**Live App:** [brainbridge-nu.vercel.app](https://brainbridge-nu.vercel.app) · **API Health:** [brainbridge-drkv.onrender.com/api/healthz](https://brainbridge-drkv.onrender.com/api/healthz)

</div>

---

## Product Screenshots

> Captured directly from an isolated BrainBridge instance seeded with sample workspace data (`docs/DEMO.md`) using headless Chromium.

<table>
  <tr>
    <td width="50%">
      <strong>Continuity Dashboard</strong><br>
      <sub>Organization pulse, setup readiness checklist, and pending review triggers.</sub><br><br>
      <img src="docs/screenshots/dashboard.png" alt="BrainBridge Dashboard">
    </td>
    <td width="50%">
      <strong>Explainable Risk Radar</strong><br>
      <sub>Concentration, documentation coverage, freshness, and backup factor breakdown per area.</sub><br><br>
      <img src="docs/screenshots/risk-radar.png" alt="BrainBridge Continuity Risk Radar">
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>AI Knowledge-Capture Interview</strong><br>
      <sub>Adaptive follow-up questions referencing tools/terms mentioned by the expert across 7 handover topics.</sub><br><br>
      <img src="docs/screenshots/ai-interview.png" alt="BrainBridge AI Knowledge-Capture Interview">
    </td>
    <td width="50%">
      <strong>Peer Verification Queue</strong><br>
      <sub>Human-in-the-loop review with extracted steps, edge cases, open gaps, and stale re-review alerts.</sub><br><br>
      <img src="docs/screenshots/knowledge-review.png" alt="BrainBridge Review Queue">
    </td>
  </tr>
</table>

<div align="center">
  <strong>Evidence-Grounded Organizational Assistant</strong><br>
  <sub>Verified knowledge ranked first, inline citations, confidence labels, and explicit refusal when no evidence exists.</sub><br><br>
  <img src="docs/screenshots/assistant-citations.png" alt="BrainBridge Grounded Assistant with Citations" width="88%">
</div>

---

## Problem Statement and Solution

When an experienced person leaves a team, the static files stay and the operational know-how goes: which alert actually matters, who to escalate to at night, and which workaround saves an outage when the runbook fails.

**BrainBridge captures and verifies that knowledge before it leaves.** It scores where a team depends on one person, interviews the expert to turn tacit experience into structured documentation, enforces peer review before publishing, guides a successor through evidence-backed transfer tasks, and lets colleagues query verified memory with citations.

---

## How BrainBridge Works

```mermaid
flowchart LR
    R["⚠️ Find the risk<br/>Manager / HR"] --> C["🎙️ Capture<br/>Expert"]
    C --> V["✅ Verify<br/>Reviewer"]
    V --> T["🔁 Transfer<br/>Successor"]
    T --> Q["💬 Ask<br/>Everyone"]
    Q -.->|"overdue knowledge<br/>returns to review"| V

    classDef risk fill:#cf3f3a,stroke:#a8322e,color:#ffffff
    classDef expert fill:#e8960f,stroke:#b87408,color:#1a2532
    classDef safe fill:#25836e,stroke:#1f6f5d,color:#ffffff
    class R risk
    class C expert
    class V,T,Q safe
```

### Knowledge Lifecycle & Review Cycle

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Draft: written by hand
    [*] --> Review: generated from interview
    Draft --> Review: submit
    Review --> Draft: request changes
    Review --> Verified: peer approve
    Review --> Rejected: reject
    Verified --> Review: content edited
    Verified --> Outdated: mark outdated
    Outdated --> Review: resubmit
    Rejected --> Draft: restore
```

Verified items become due for re-verification after **90 days** by default (Admins can configure **30, 60, 90, or 180 days** in workspace settings), and prior versions remain preserved in `knowledge_versions`.

---

## Key Features

| | Capability | What it delivers | Implementation |
| :---: | --- | --- | --- |
| ⚠️ | **Explainable risk radar** | Per-area `0–100` score broken down into Expertise, Documentation, Freshness, and Backup factors with plain-English reasons. | [`risk.py`](apps/api/app/routers/risk.py) |
| 🎙️ | **Adaptive interviews** | Voice (Web Speech API) or typed capture across 7 handover topics; skips covered areas and drills down on vague answers. | [`interviews.py`](apps/api/app/routers/interviews.py), [`interview_engine.py`](apps/api/app/interview_engine.py) |
| 📄 | **Handover packs** | Generates steps, exceptions, contacts, tools, open gaps, and transcript evidence; exports to Word/print-to-PDF. | [`handover.py`](apps/api/app/routers/handover.py) |
| ✅ | **Peer verification** | Reviewer approves, requests changes, or rejects drafts; authors and item owners cannot verify their own items. | [`knowledge.py`](apps/api/app/routers/knowledge.py) |
| 🔁 | **Successor transfer plans** | Ordered checklists with written completion evidence, due dates, and independent reviewer sign-off before backup credit applies. | [`transfers.py`](apps/api/app/routers/transfers.py) |
| 💬 | **Grounded assistant** | Ranks verified knowledge above unverified document uploads (`BYTEA` + chunked passages) and refuses to guess without evidence. | [`assistant.py`](apps/api/app/routers/assistant.py) |

### Risk Scoring & Practical Decisions

[`compute_risks()`](apps/api/app/routers/risk.py) computes a deterministic weighted score (not a black-box prediction):

| Factor | Weight | Triggers high factor score when |
| --- | :---: | --- |
| **Expertise concentration** | 30% | One person owns most items in an area (or an owner account is deactivated) |
| **Backup readiness** | 30% | No second active expert or verified successor exists (`100` with ≤1 expert, reduced by `-20` when an open transfer plan is active) |
| **Documentation gaps** | 20% | Average interview/documentation coverage across the area's items is low |
| **Freshness** | 20% | Items are marked `Outdated` or haven't been verified recently (90-day window) |

| Score | Band | Recommended Action |
| :---: | --- | --- |
| **0 – 34** | 🟢 Low | Resilient coverage; maintain standard 30–180 day re-verification cycle |
| **35 – 54** | 🟡 Medium | Fill missing handover slots and schedule overdue item reviews |
| **55 – 69** | 🟠 High | Request a targeted expert interview and identify a backup owner |
| **70 – 100** | 🔴 Critical | Single-owner / unbacked risk; launch a Transfer Plan and assign a Successor immediately |

---

## Product Architecture

```mermaid
flowchart LR
    B["Browser"] -->|"HTTPS + HttpOnly Cookie"| W["Website (Next.js 15 · React 19)<br/>Vercel (apps/web)"]
    W -->|"/api/* rewrite + signed x-bb-visitor"| A["Backend API (FastAPI · Python 3.12)<br/>Render (apps/api)"]
    A -->|"psycopg 3 + pgvector"| D[("PostgreSQL + pgvector<br/>Neon (neondb)")]
    A -.->|"Optional LLM (with fallback)"| L["Google Gemini -> Groq"]
    A -.->|"Optional Email"| M["SMTP Delivery"]
```

### Component Responsibilities

| Layer | Responsibility |
| --- | --- |
| **Frontend (`apps/web`)** | App Router UI, TanStack Query caching/prefetching, client validation, and `middleware.ts` that signs visitor IP/timestamp/nonce (`x-bb-visitor`) on auth/signup routes. Never accesses PostgreSQL directly in the deployed architecture. |
| **Backend API (`apps/api`)** | Stateless FastAPI REST service enforcing auth cookies, RBAC, tenant scoping, disclosure redaction, rate limiting, interview engine, PDF text ingestion (`pypdf`), and hybrid retrieval. No Redis or separate background worker required. |
| **PostgreSQL + `pgvector`** | Stores all relational records, uploaded file binaries (`document_files.content` `BYTEA`), `vector(256)` embeddings + HNSW index (`embeddings_hnsw_idx`), revoked sessions, and rate-limit windows. |
| **Optional Integrations** | External LLMs (Gemini / Groq) for interview phrasing & optional AI-rewritten answers; SMTP server for workspace signup verification, invitations, and password reset emails. |

### Database Initialization & Migrations

Schema management is handled automatically by [`apps/api/app/db.py`](apps/api/app/db.py) inside an atomic transaction guarded by `pg_advisory_xact_lock(424242)`:

- **Local development:** When `DATABASE_URL` / `POSTGRES_URL` is unset, `db.py` starts an embedded PostgreSQL instance (`pgserver`) in `apps/api/.pgdata`, applies [`apps/api/app/schema.sql`](apps/api/app/schema.sql), and seeds sample workspaces unless `DEMO_DATA=0`. **Docker is completely optional.**
- **Production startup & compatibility checks:** `ensure_ready()` first validates required production secrets (`AUTH_SECRET`, `PROXY_SECRET`), checks for schema incompatibility (`_reject_planned_schema()` aborts cleanly if pointed at a database initialized from the unused draft schema in `database/migrations/`), verifies whether all tables/indexes/added columns from `schema.sql` exist (`_is_up_to_date()`), applies only missing objects idempotently, and **never** inserts demo data unless `DEMO_DATA=1` is explicitly set.
- **Future upgrades:** Schema evolution uses additive idempotent updates in `schema.sql` and documented backup-first upgrade steps in [`database/README.md`](database/README.md). There is **no automatic down-migration**; code rollbacks preserve additive tables/columns, and full recovery uses `pg_dump` / `pg_restore` or a Neon branch.

---

## AI and Retrieval Implementation

BrainBridge is **not** a generic neural-embedding RAG wrapper. All AI behavior spans four explicit, inspectable layers across [`ai_provider.py`](apps/api/app/ai_provider.py), [`interview_engine.py`](apps/api/app/interview_engine.py), [`embeddings.py`](apps/api/app/embeddings.py), and [`assistant.py`](apps/api/app/routers/assistant.py):

1. **LLM-Generated Interview Turns & Draft Extraction (`ai_provider.py`):** When `GEMINI_API_KEY` (default chain starting at `gemini-3.5-flash-lite`) or `GROQ_API_KEY` (`llama-3.3-70b-versatile`) is set and `aiProcessing` is enabled for the organization, the LLM receives the interview topic and recent transcript and must return strict JSON mapped to the 7 handover slots. Extracted drafts filter candidate quotes against real user transcript text and enforce a repetition guard before updating interview state.
2. **Deterministic Rule-Based Interview Fallback (`interview_engine.py`, `bb-rules-engine v1.0`):** Whenever no API key is configured, an Admin disables `aiProcessing`, or a provider fails/times out/returns invalid JSON, the rule engine selects the next uncovered slot, references tools or specifics detected in the expert's previous reply, asks concrete follow-ups, and synthesizes a structured handover item deterministically.
3. **Hybrid Lexical + Hashed-Word Vector Retrieval (`embeddings.py`, `bb-hash-embed v1`):** Document passages and verified knowledge chunks are converted locally into **256-dimensional** L2-normalized vectors using deterministic **signed BLAKE2b feature hashing over unigrams and bigrams** — **no external embedding API is used**. [`assistant.py`](apps/api/app/routers/assistant.py) applies SQL visibility filters *before* scoring, combines lexical token matches with `pgvector` cosine similarity, weights overdue verified knowledge (`0.5×`) behind current verified items (`1.0×`), and searches uploaded `document_chunks` as clearly labeled unverified sources.
4. **Quoted vs. Evidence-Grounded Assistant Answers (`assistant.py`):** By default (`aiAnswers: false`), the assistant constructs answers strictly by quoting stored verified items and passages with inline `[n]` citations (or refusing when evidence is insufficient). When an organization Admin explicitly enables `aiAnswers` **and** a provider key is set, `grounded_answer()` sends only matched non-`Restricted` source snippets and requires every paragraph in the LLM response to carry valid `[n]` citations; otherwise the response is discarded and the verbatim quoted answer is returned.

```mermaid
sequenceDiagram
    autonumber
    actor E as Expert
    participant A as FastAPI (/api/interviews)
    participant L as Gemini / Groq (Optional)
    participant R as bb-rules-engine v1.0
    actor V as Reviewer

    E->>A: Start interview & answer question
    alt Key set & aiProcessing enabled
        A->>L: Transcript + 7-slot schema
        alt Valid JSON & passes checks
            L-->>A: Next targeted follow-up question
        else Timeout / invalid / error
            A->>R: Automatic fallback
            R-->>A: Deterministic next question
        end
    else No key or AI disabled by Admin
        A->>R: Local rule evaluation
        R-->>A: Deterministic next question
    end
    E->>A: Finish interview -> Handover draft (Review)
    V->>A: Peer approves, requests changes, or rejects
```

---

## Security and Permissions

### Role Matrix

| Role | Distinction & Primary Responsibilities |
| --- | --- |
| **Employee** | Domain expert: creates knowledge drafts, completes AI interviews, uploads documents, and queries the assistant. Sees workspace non-Restricted items plus their own items. |
| **Successor** | Assigned learner on Transfer Plans: marks assigned transfer tasks `In Progress` / `Completed` with written evidence. **Cannot verify their own readiness** or view org-wide Risk Radar until promoted. |
| **HR** | Workforce continuity planner: views org-wide Risk Radar, launches Transfer Plans, and requests interviews from experts — without reviewer approval or `Restricted` access. |
| **Reviewer** | Knowledge quality gatekeeper: approves, requests changes on, or rejects knowledge items, verifies successor readiness on Transfer Plans, and can view `Restricted` items across the organization. |
| **Manager** | Combines HR planning (Risk Radar, Transfer Plans, interview requests) with Reviewer verification and `Restricted` visibility. |
| **Admin** | Full planning + review capabilities plus workspace administration (`/admin`: inviting users, deactivating accounts, settings, demo reset). Cannot self-approve own knowledge or readiness. |

<details>
<summary><strong>Compact Role Capability Grid</strong></summary>

| Action | Employee | Successor | HR | Reviewer | Manager | Admin |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| Write knowledge, interviews, documents, assistant | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| View org-wide Risk Radar, plan transfers, request interviews | | | ✅ | ✅ | ✅ | ✅ |
| Verify knowledge items & successor transfer readiness | | | | ✅ | ✅ | ✅ |
| View all `Restricted` items (owners always see their own) | | | | ✅ | ✅ | ✅ |
| Manage workspace users, roles & settings | | | | | | ✅ |

</details>

### External AI Data Handling & Privacy Disclosure

> [!IMPORTANT]
> **Understand what leaves the database when external AI keys are configured:**
> - **Data sent to providers:** When `GEMINI_API_KEY` or `GROQ_API_KEY` is set on the API server, **interview topics and expert answers** are sent to Google Gemini (or Groq fallback) **by default** (`aiProcessing: true` in `DEFAULT_ORG_SETTINGS`). When an Admin also turns on **AI-written assistant answers** (`aiAnswers: true`, off by default), **user questions and matched non-`Restricted` source snippets** are sent to the configured provider.
> - **Confidentiality protection:** Knowledge items marked **`Restricted`** (and documents linked to them) are **never** forwarded to external LLMs for assistant answer generation, and user-supplied text is isolated in prompt-injection guards.
> - **Administrator controls:** Workspace Admins can toggle both `aiProcessing` and `aiAnswers` at any time under **Administration → Settings** (`PATCH /api/org`). When disabled (or when no provider keys are configured), **zero interview or knowledge text leaves PostgreSQL** and the built-in rule engine handles every operation locally.
> - **Provider retention:** Any data transmitted while external AI features are enabled is governed by Google Gemini's or Groq's API data handling and retention policies rather than solely your PostgreSQL database.

### Implemented Application Protections

- **Server-side tenant & disclosure enforcement:** Every query scopes by authenticated `organization_id`. Redacted audit templates and visibility queries hide `Restricted` items, documents, search hits, and restricted titles from unauthorized users.
- **Session & credential security:** Passwords hashed with `scrypt` (`16384/8/1`); `HttpOnly`, `SameSite=Lax` (`Secure` in production) HMAC-SHA256 session cookies (`AUTH_SECRET`) with server-side revocation (`revoked_sessions`) and per-user session invalidation (`sessions_valid_from`).
- **Signed proxy & abuse protection:** In production, FastAPI refuses sign-in/sign-up/reset requests without a single-use HMAC `x-bb-visitor` signature from Next.js (`PROXY_SECRET`) and tracks hashed rate-limit counters in `login_attempts`.

*(Note: Security controls above reflect implemented code in `apps/api` and `apps/web` and repository tests rather than an external third-party audit.)*

---

## Quick Start

> For detailed instructions and troubleshooting, see **[docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md)** first.

**Prerequisites:** **Python 3.12**, **Node.js 22+**. No cloud accounts, API keys, Docker setup, or manual PostgreSQL installation are required for local development — when `DATABASE_URL` is unset, FastAPI automatically launches an embedded PostgreSQL (`pgserver`) inside `apps/api/.pgdata`, creates the schema, seeds demo workspaces (`docs/DEMO.md`), and writes emails as `.txt` files under `apps/api/.outbox/`. **Docker is optional.**

### 1. Install Dependencies

<details open>
<summary><strong>Windows PowerShell</strong></summary>

```powershell
git clone https://github.com/AkshatMishra007/BrainBridge.git
cd BrainBridge
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r apps/api/requirements-dev.txt

cd apps/web
npm ci
cd ../..
```

</details>

<details>
<summary><strong>macOS, Linux, or Git Bash</strong></summary>

```bash
git clone https://github.com/AkshatMishra007/BrainBridge.git
cd BrainBridge
python3.12 -m venv .venv
source .venv/bin/activate          # Git Bash: source .venv/Scripts/activate
pip install -r apps/api/requirements-dev.txt

cd apps/web
npm ci
cd ../..
```

</details>

### 2. Run API & Frontend (Two Terminals)

```bash
# Terminal 1 — FastAPI backend (port 8000, activates .venv first)
cd apps/api
uvicorn index:app --port 8000 --reload
```

```bash
# Terminal 2 — Next.js frontend (port 3000)
cd apps/web
npm run dev
```

Open **[`http://localhost:3000`](http://localhost:3000)** (API health: [`http://127.0.0.1:8000/api/healthz`](http://127.0.0.1:8000/api/healthz) · dev Swagger docs: [`http://127.0.0.1:8000/api/docs`](http://127.0.0.1:8000/api/docs)).
For a faster production-mode local run, build `apps/web` with matching `BACKEND_URL` and `PROXY_SECRET` per [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md#faster-pages-on-your-own-machine).

### Optional: External Local PostgreSQL or Docker

FastAPI reads real process environment variables (`os.environ`), not `.env` files. Set `DATABASE_URL` before starting `uvicorn` (or start the optional Postgres + `pgvector` container with `docker compose up -d`):

```powershell
# Windows PowerShell example
$env:DATABASE_URL = "postgresql://brainbridge:brainbridge_dev_password@127.0.0.1:5432/brainbridge"
```

### Troubleshooting (PostgreSQL & Local Ports)

| Symptom | Cause & Fix |
| --- | --- |
| **`ECONNREFUSED 127.0.0.1:8000`** | API isn't running or uses another port. Start Terminal 1 first, or pass matching `BACKEND_URL=http://127.0.0.1:<port>` to `apps/web`. |
| **`Address already in use` (`54399` / `8000` / `3000`)** | Stop leftover `uvicorn`, `node`, or `postgres` processes, or move ports / set `BRAINBRIDGE_PGDATA` to a fresh directory. |
| **`created from the planned schema` error** | `DATABASE_URL` points to a DB initialized from `database/migrations/`. Point `DATABASE_URL` at an empty DB with `vector` enabled (see [database/README.md](database/README.md)). |
| **Voice input unavailable** | Uses browser Web Speech API (`SpeechRecognition`) — requires Chrome or Edge with microphone permission. |

---

## Deployment

BrainBridge runs in production across **Vercel (`apps/web`)**, **Render (`apps/api`)**, and **Neon PostgreSQL (`pgvector`)**. Keep the API host and Neon database in the **same cloud region** (several sequential queries run per page load).

| Component | Host | Root Directory | Live Address |
| --- | --- | --- | --- |
| Website | Vercel | `apps/web` | [brainbridge-nu.vercel.app](https://brainbridge-nu.vercel.app) |
| Backend API | Render | `apps/api` | [brainbridge-drkv.onrender.com/api/healthz](https://brainbridge-drkv.onrender.com/api/healthz) |
| Database | Neon | — | Private PostgreSQL (`pgvector`) |

<details>
<summary><strong>Step-by-Step Deployment Setup (Vercel + Render + Neon)</strong></summary>

1. **Neon:** Create an empty PostgreSQL database with `pgvector` enabled in `public`. Do **not** run SQL from `database/migrations/`; FastAPI creates all 21 tables from `apps/api/app/schema.sql` automatically on first startup.
2. **Render Web Service (`apps/api`, Python 3.12):**
   - **Build Command:** `pip install -r requirements.txt uvicorn` *(runtime `apps/api/requirements.txt` omits `uvicorn` for Vercel runtimes)*
   - **Start Command:** `uvicorn index:app --host 0.0.0.0 --port $PORT`
   - **Env Vars:** `NODE_ENV=production`, `DATABASE_URL`, `AUTH_SECRET` (32+ chars), `PROXY_SECRET` (32+ chars), plus optional `APP_URL`/`SMTP_*` and `GEMINI_API_KEY`/`GROQ_API_KEY`.
3. **Vercel Website Project (`apps/web`):**
   - **Env Vars:** `BACKEND_URL` pointing to your Render service URL and `PROXY_SECRET` matching Render's exact value.
4. **First Admin (if SMTP is not configured):**
   ```bash
   cd apps/api && python -m app.manage create-workspace --organization "Your Company" --name "Your Name" --email you@company.com
   ```

> [!WARNING]
> **`DEMO_DATA=1` security notice:** Production leaves the database empty by default. Setting `DEMO_DATA=1` creates demo organizations (`Acme Payments`, `Globex Logistics`) whose accounts use the **publicly documented password in [docs/DEMO.md](docs/DEMO.md)**. Only enable `DEMO_DATA=1` in non-sensitive demo environments, or remove demo workspaces later with `python -m app.manage remove-demo`.

</details>

<details>
<summary><strong>Environment Variables Reference (never commit real secrets)</strong></summary>

| Variable | Where | Required in Prod | Purpose |
| --- | --- | :---: | --- |
| `DATABASE_URL` | API | Yes | PostgreSQL connection string (`pgvector` required) |
| `AUTH_SECRET` | API | Yes | Signs sessions & keys rate-limit hashes (`openssl rand -hex 32`) |
| `PROXY_SECRET` | API & Web | Yes | Same 32+ char secret shared between Next.js middleware & FastAPI |
| `BACKEND_URL` | Web | Yes | FastAPI base URL (`next build` / `next start`) |
| `NODE_ENV` | API | Yes | `production` |
| `APP_URL` | API | Email | Public `https://` website URL used in confirmation/invite/reset links |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` | API | Email | Outbound SMTP delivery (`587`/`465`) |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | API | No | Optional LLM providers (Gemini tried first, Groq fallback) |
| `DEMO_DATA` | API | No | `1` seeds public-password demo data in prod; `0` keeps local DB empty |

Full template: [`.env.example`](.env.example).

</details>

---

## Project Structure

```text
BrainBridge/
├── apps/
│   ├── api/            FastAPI service (index.py, routers/, AI/rule engines, schema.sql)
│   └── web/            Next.js 15 frontend (pages, TanStack Query hooks, proxy middleware)
├── docs/               Setup, deployment, demo script, and verified UI screenshots
├── database/           Schema upgrade notes & unused draft migrations/
├── tests/              Python product/security suites, Node HTTP/proxy suites, Playwright E2E
└── infrastructure/     Docker & container configs
```

<details>
<summary><strong>API Router Modules (apps/api/app/routers)</strong></summary>

| Modules | Scope |
| --- | --- |
| `auth`, `signup`, `account` | Sign-in, workspace registration, email verification, password reset |
| `knowledge`, `documents` | Knowledge CRUD, immutable versions, review state machine, `BYTEA` PDF/text upload |
| `interviews`, `handover` | Interactive Q&A turns, slot coverage, handover export |
| `risk`, `transfers` | Deterministic risk scoring, transfer plans, task completion evidence |
| `assistant`, `dashboard`, `org` | Hybrid search/citations, workspace dashboard, Admin settings & member management |

</details>

---

## Testing

All test suites run against **isolated temporary databases** (never point `TEST_DATABASE_URL` or `BASE_URL` at a live database or deployed site). Verified results on commit `cc0e200` (before docs-only updates):

| Suite | Scope | Latest Verified Run |
| --- | --- | --- |
| `pytest tests/security` (incl. `test_two_processes.py`, `test_upgrade_and_backup.py`) | Tenant isolation, RBAC, disclosure, sessions, concurrency, backup/upgrade | **515 passed** (`501 + 10 + 4`) |
| `pytest tests/product` | API logic, knowledge versions, risk math, hybrid retrieval, N+1 query bounds | **94 passed** (+ N+1 query-count checks) |
| Node E2E & security suites (`e2e-api`, `restricted-titles`, `login-proxy`, `backend-url` with `ROUTING_TEST=1`) | Live HTTP API, proxy signing, build/routing safety | **49 passed** (`13 + 18 + 5 + 13`) |
| Playwright browser suites (`test_navigation.py`, `test_journeys.py`) | Tab prefetch/caching, zero full-page reloads, empty-DB full org E2E journey | **27 passed** (`13 + 14`, verified on consecutive runs) |
| Frontend static & build checks (`npm run typecheck`, `next build`) | TypeScript & production bundle | **Passed** |

<details>
<summary><strong>Commands to Run Locally</strong></summary>

```bash
# Python product & security tests (uses throwaway temp databases)
python -m pytest tests/product tests/security

# Frontend typecheck & production build
cd apps/web && npm run typecheck
BACKEND_URL=http://127.0.0.1:8000 PROXY_SECRET=0123456789abcdef0123456789abcdef npm run build

# Playwright browser tests (see tests/README.md for server setup)
pip install playwright && python -m playwright install chromium
BASE_URL=http://localhost:3000 python -m pytest tests/browser/test_navigation.py
```

</details>

See [`tests/README.md`](tests/README.md) for hosted-mode proxy (`PROXY_TEST=1`) and empty-DB browser journey steps.

---

## Limitations

- **Hashed-word retrieval (`bb-hash-embed v1`):** Cosine similarity in `pgvector` runs over deterministic unigram + bigram word hashes (`256d`). This is fast, dependency-free, and reproducible, but does not capture semantic synonyms the way a neural embedding model would.
- **Text-extractable documents only:** Uploads support PDF, DOCX, TXT, and MD up to 20 MB (capped at **3 MB** when hosted behind Vercel's 4.5 MB proxy body limit). Scanned PDFs without embedded text fail text extraction (`No text could be read`).
- **Voice capture browser support:** Voice-to-text interviews rely on the browser's Web Speech API and require **Chrome or Edge** with microphone access; typed mode works in any modern browser.
- **No external background queue:** Document indexing runs inline on upload (with batch retry on later API startups/visits) rather than a dedicated worker queue.

---

## Documentation and Author

| Guide | Purpose |
| --- | --- |
| [docs/DEMO.md](docs/DEMO.md) | 5-minute interactive demo walkthrough and seeded demo roles |
| [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) | Local development setup, embedded DB details, and troubleshooting |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Production deployment checklist, host limits, previews, and backups |
| [database/README.md](database/README.md) | `schema.sql` lifecycle, upgrade steps, and draft `migrations/` notes |
| [tests/README.md](tests/README.md) | Full automated test runner instructions |

### Developed by

**Akshat Mishra** ([@AkshatMishra007](https://github.com/AkshatMishra007)), B.Tech CSE (AI & ML), Dronacharya College of Engineering, Gurugram.

<div align="center"><br><b>People leave. Knowledge shouldn’t.</b></div>
