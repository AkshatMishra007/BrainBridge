<div align="center">

<img src="apps/web/src/app/icon.svg" width="96" alt="BrainBridge logo">

# BrainBridge

### People leave. Knowledge shouldn’t.

Capture what experts know, have it verified, and hand it to the person who takes over.

[![Open the live app](https://img.shields.io/badge/Open_the_live_app-25836E?style=for-the-badge&logo=vercel&logoColor=white)](https://brainbridge-nu.vercel.app)
[![5-minute demo](https://img.shields.io/badge/5--minute_demo-1A2532?style=for-the-badge&logo=readme&logoColor=white)](docs/DEMO.md)
[![Run it locally](https://img.shields.io/badge/Run_it_locally-E8960F?style=for-the-badge&logo=gnubash&logoColor=white)](#quick-start)

![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?style=flat-square&logo=nextdotjs&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-20232A?style=flat-square&logo=react&logoColor=61DAFB)
![TypeScript 5](https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![PostgreSQL and pgvector](https://img.shields.io/badge/PostgreSQL_16-pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)

[How it works](#how-it-works) · [Features](#what-it-does) · [Architecture](#architecture) · [Quick start](#quick-start) · [Deployment](#deployment) · [Tests](#tests) · [Docs](#documentation)

**Live App:** [brainbridge-nu.vercel.app](https://brainbridge-nu.vercel.app) · **API Health:** [brainbridge-drkv.onrender.com/api/healthz](https://brainbridge-drkv.onrender.com/api/healthz)

</div>

---

When an experienced person leaves a team, the documents stay and the know-how goes: which alert matters, who to call at night, what to do when the usual steps fail.

**BrainBridge finds that knowledge before it leaves.** It shows where a team depends on one person, interviews that person, has a colleague verify the result, and guides a successor until they can prove they are ready. Everyone else can then ask questions and get answers with sources.

## How it works

```mermaid
flowchart LR
    R["⚠️ Find the risk<br/>Manager"] --> C["🎙️ Capture<br/>Expert"]
    C --> V["✅ Verify<br/>Reviewer"]
    V --> T["🔁 Transfer<br/>Successor"]
    T --> Q["💬 Ask<br/>Everyone"]
    Q -.->|"overdue knowledge<br/>goes back to review"| V

    classDef risk fill:#cf3f3a,stroke:#a8322e,color:#ffffff
    classDef expert fill:#e8960f,stroke:#b87408,color:#1a2532
    classDef safe fill:#25836e,stroke:#1f6f5d,color:#ffffff
    class R risk
    class C expert
    class V,T,Q safe
```

## What it does

| | Feature | What you get |
| :---: | --- | --- |
| ⚠️ | **Risk score** | Every area gets a score, and the reasons for it in plain words. |
| 🎙️ | **AI interview** | By voice or by typing. Vague answers get one follow-up question, and topics already covered are skipped. |
| 📄 | **Handover document** | Steps, exceptions, contacts, tools and open gaps, with the transcript as evidence. Print to PDF or download for Word. |
| ✅ | **Review** | A reviewer approves, asks for changes or rejects. Nobody can verify what they own or wrote. |
| 🔁 | **Transfer plans** | Tasks, evidence and a due date. Someone other than the successor confirms that they are ready. |
| 💬 | **Assistant** | Verified knowledge comes first, uploaded documents are marked as unverified, and without evidence it says so. |

## Architecture

```mermaid
flowchart LR
    B["Browser"] -->|"HTTPS, HttpOnly cookie"| W["Website<br/>Next.js 15 · React 19<br/>Vercel"]
    W -->|"/api/* passed on<br/>sign-in requests signed"| A["API<br/>FastAPI · Python 3.12<br/>Render"]
    A -->|"psycopg 3"| D[("Database<br/>PostgreSQL · pgvector<br/>Neon")]
    A -.->|"optional"| L["Gemini, then Groq"]
    A -.->|"optional"| M["Email over SMTP"]

    classDef web fill:#25836e,stroke:#1f6f5d,color:#ffffff
    classDef api fill:#1a2532,stroke:#40c9ac,color:#ffffff
    classDef data fill:#e8960f,stroke:#b87408,color:#1a2532
    classDef ext fill:#5d6875,stroke:#8a939d,color:#ffffff
    class B,L,M ext
    class W web
    class A api
    class D data
```

- **One database, no extra services.** Text, vectors and uploaded files all live in PostgreSQL. There is no Redis and no separate worker.
- **The API creates its own tables** from [`schema.sql`](apps/api/app/schema.sql) when it starts, and keeps existing data.
- **It works without any AI key.** Built-in rules run the interview, and the assistant quotes stored text.

### What happens in an interview

```mermaid
sequenceDiagram
    autonumber
    actor E as Expert
    participant A as API
    participant L as Gemini or Groq
    participant R as Built-in rules
    actor V as Reviewer
    E->>A: Starts an interview about a topic
    A-->>E: First question
    loop Until 7 topics are covered, or 10 questions
        E->>A: Answer, typed or spoken
        A->>L: Asks for the next question, if a key is set
        alt Usable reply
            L-->>A: Next question
        else No key, error or invalid reply
            A->>R: Takes over
            R-->>A: Next question
        end
        A-->>E: Next question
    end
    E->>A: Finishes
    A-->>E: Handover document, with open gaps marked
    A->>V: Appears in the review queue
    V->>A: Approves, requests changes or rejects
```

The seven topics are purpose and trigger, steps, exceptions, people, tools, successor readiness, and lessons learned.

### The life of a knowledge item

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Draft: written by hand
    [*] --> Review: from an interview
    Draft --> Review: submit
    Review --> Draft: request changes
    Review --> Verified: approve
    Review --> Rejected: reject
    Verified --> Review: content edited
    Verified --> Outdated: mark outdated
    Outdated --> Review: submit again
    Rejected --> Draft: restore
```

Verified items are due for another check after 90 days by default. An Admin can choose 30, 60, 90 or 180. Items can also be archived and restored, and earlier versions stay readable.

### How risk is scored

| Factor | Weight | | Goes up when |
| --- | :---: | --- | --- |
| **Expertise** | 30% | `██████` | one person owns most of the area |
| **Backup** | 30% | `██████` | nobody else could take over |
| **Documentation** | 20% | `████` | topics are missing |
| **Freshness** | 20% | `████` | nothing was verified lately |

| 🟢 Low | 🟡 Medium | 🟠 High | 🔴 Critical |
| :---: | :---: | :---: | :---: |
| below 35 | 35 to 54 | 55 to 69 | 70 and above |

It is a fixed formula, not a prediction: see [`risk.py`](apps/api/app/routers/risk.py). A verified successor counts as a second expert, so finishing a transfer lowers the score.

## Who can do what

| | Employee | Successor | HR | Reviewer | Manager | Admin |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| Write knowledge, give interviews, upload, ask | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Plan transfers, request interviews | | | ✅ | ✅ | ✅ | ✅ |
| See the risk of every area | | | ✅ | ✅ | ✅ | ✅ |
| Verify knowledge and readiness | | | | ✅ | ✅ | ✅ |
| See all Restricted items | | | | ✅ | ✅ | ✅ |
| Manage people and settings | | | | | | ✅ |

Owners always see their own Restricted items. Nobody can verify their own knowledge or their own readiness, including Admins.

## Security

- **Separate organizations.** Data is read within the signed-in person's organization, checked on the server.
- **Restricted stays restricted.** The item, its documents and its title are hidden from people without access, in search, answers and activity too.
- **Accounts.** Passwords are hashed with scrypt. Sessions are signed, HTTP-only and can be ended on the server. Sign-in and sign-up attempts are limited.
- **Signed proxy.** In production, the API refuses sign-in and sign-up requests that did not come through the website.
- **AI under control.** With a key set, interview answers go to the AI provider unless an Admin turns that off. AI-written assistant answers are off until an Admin turns them on, and Restricted items are never sent for them.

## Quick start

You need **Python 3.12** and **Node.js 22**. No keys, accounts or database: the API brings its own PostgreSQL for development, filled with a demo company.

**1. Install once**

<details open>
<summary><b>Windows PowerShell</b></summary>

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
<summary><b>macOS, Linux or Git Bash</b></summary>

```bash
git clone https://github.com/AkshatMishra007/BrainBridge.git
cd BrainBridge
python3.12 -m venv .venv
source .venv/bin/activate          # Git Bash: source .venv/Scripts/activate
pip install -r apps/api/requirements-dev.txt
cd apps/web && npm ci && cd ../..
```

</details>

**2. Start both parts**, each in its own terminal, from the repository folder

```bash
# Terminal 1: API and database. Activate .venv first, as above.
cd apps/api
uvicorn index:app --port 8000 --reload
```

```bash
# Terminal 2: website
cd apps/web
npm run dev
```

**3. Open <http://localhost:3000>** and sign in with a demo account from [docs/DEMO.md](docs/DEMO.md), or create your own organization. Emails are not sent: each one is saved as a text file in `apps/api/.outbox`.

> [!TIP]
> `npm run dev` compiles pages while you work, so switching tabs is slower than in the finished website. To present BrainBridge on your machine, use the production build described in [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md#faster-pages-on-your-own-machine).

The API lists its endpoints at <http://localhost:8000/api/docs>, on your machine only.

## Deployment

| Part | Host | Folder | Address |
| --- | --- | --- | --- |
| Website | Vercel | `apps/web` | [brainbridge-nu.vercel.app](https://brainbridge-nu.vercel.app) |
| API | Render | `apps/api` | [brainbridge-drkv.onrender.com](https://brainbridge-drkv.onrender.com/api/healthz) |
| Database | Neon | | not public |

<details>
<summary><b>Deploy your own copy</b></summary>

1. **Neon:** create a PostgreSQL database. Leave it empty and do not run the files in `database/migrations`: they are a design for later.
2. **Render**, web service with root directory `apps/api` and Python 3.12:
   - Build: `pip install -r requirements.txt uvicorn`
   - Start: `uvicorn index:app --host 0.0.0.0 --port $PORT`
   - Set `NODE_ENV=production`, `DATABASE_URL`, `AUTH_SECRET` and `PROXY_SECRET`.
3. **Vercel**, project with root directory `apps/web`: set `BACKEND_URL` to the Render address and `PROXY_SECRET` to **the same value** as on Render.
4. **First Admin:** with email set up, create the organization on the website. Without email, use the command in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Keep the API and the database in the same region. Each page asks the database several questions in a row, so distance adds up.

</details>

<details>
<summary><b>Environment variables</b></summary>

| Variable | Where | Needed | Purpose |
| --- | --- | --- | --- |
| `DATABASE_URL` | API | Production | PostgreSQL with pgvector |
| `AUTH_SECRET` | API | Production | Signs sessions. 32 or more random characters |
| `PROXY_SECRET` | API and website | Production | Proves that a sign-in came through the website. Same value in both |
| `BACKEND_URL` | Website | Production | Address of the API |
| `NODE_ENV` | API | Production | `production` |
| `APP_URL` | API | For email | Public `https://` address of the website, used in links |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` | API | For email | Confirmations, invitations and password resets |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | API | Optional | AI for interviews and written answers. Gemini is tried first |
| `DEMO_DATA` | API | Optional | `1` adds the demo companies to a new production database. Their password is public |

Create a secret with `openssl rand -hex 32`. Never commit real values. The API reads environment variables, not a `.env` file. All settings: [`.env.example`](.env.example).

</details>

## Project structure

```text
BrainBridge/
├── apps/
│   ├── api/            FastAPI service
│   │   ├── index.py       entry point
│   │   └── app/           routers, interview engine, retrieval, schema.sql
│   └── web/            Next.js website
│       └── src/           pages, components, hooks
├── tests/              product, security, HTTP and browser tests
├── docs/               setup, deployment, demo
├── database/           notes, and a design for later
└── infrastructure/     Docker files
```

<details>
<summary><b>API modules</b></summary>

| Module in [`routers/`](apps/api/app/routers) | Covers |
| --- | --- |
| `auth`, `signup`, `account` | Sign-in, new organizations, passwords, invitations, people |
| `knowledge`, `documents` | Items, versions, review decisions, uploads and evidence links |
| `interviews`, `handover` | Questions and answers, handover documents, Word export |
| `risk`, `transfers` | Scores, transfer plans, tasks, readiness |
| `assistant` | Questions, saved answers, feedback |
| `dashboard`, `org` | Overview, activity, organization settings |

</details>

## Tests

The suite covers permissions, separation between organizations, sign-in limits, uploads, upgrades of older databases and complete user journeys in a browser.

```bash
python -m pytest tests                    # API: starts its own temporary databases
cd apps/web && npm run typecheck          # website
```

HTTP and browser tests need both programs running. The steps are in [tests/README.md](tests/README.md).

> [!WARNING]
> Never point the tests at a real database or a live site. They reset data.

## Good to know

- **Voice** uses the browser's speech recognition, which needs Chrome or Edge.
- **Uploads** can be PDF, DOCX, TXT or MD, up to 20 MB (3 MB if the API runs on Vercel). Scanned pages without text cannot be read.
- **Search** combines keywords with vectors made from hashed words. That is fast and needs no AI service, but it does not understand synonyms the way a language model does.

## Documentation

| Guide | For |
| --- | --- |
| [Demo script](docs/DEMO.md) | Presenting BrainBridge in five minutes, with demo accounts |
| [Local setup](docs/LOCAL_SETUP.md) | Running it on your machine, and fixing common problems |
| [Deployment](docs/DEPLOYMENT.md) | Hosting, settings and limits |
| [Database](database/README.md) | Backups, updates and going back |
| [Tests](tests/README.md) | Running every test |

## Developed by

**Akshat Mishra** ([@AkshatMishra007](https://github.com/AkshatMishra007)), B.Tech CSE (AI & ML), Dronacharya College of Engineering, Gurugram.

<div align="center"><br><b>People leave. Knowledge shouldn’t.</b></div>
