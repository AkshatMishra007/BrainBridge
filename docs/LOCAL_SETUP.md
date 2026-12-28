# Run BrainBridge on your own machine

Needs Python 3.12 and Node.js 22. Nothing else: the API brings its own PostgreSQL with pgvector for development, creates its
tables when it starts, and saves emails as text files. No keys or accounts are needed. Start from the repository root.

## First time

```bash
python3.12 -m venv .venv
source .venv/bin/activate                      # Windows: .venv\Scripts\activate
pip install -r apps/api/requirements-dev.txt
cd apps/web && npm ci && cd ../..
```

## Every time, in two terminals

```bash
source .venv/bin/activate && cd apps/api && uvicorn index:app --port 8000 --reload     # terminal 1: API and database
cd apps/web && npm run dev                                                             # terminal 2: website
```

Open http://localhost:3000. `http://localhost:8000/api/healthz` shows whether the API and its database work, and
`http://localhost:8000/api/docs` lists the endpoints (both only for you; production does not publish the list).

- **With demo data:** sign in as `priya@acme.test` with `BrainBridge@2026`. More people are in `docs/DEMO.md`.
- **As a new organization:** use "Create an organization". Terminal 1 shows the file in `apps/api/.outbox` with the
  confirmation email; open the link in it. Invitations and new passwords work the same way.

## Useful settings

Set them before the command, for example `DEMO_DATA=0 uvicorn ...`. `.env.example` lists all of them; the API reads real
environment variables, not a `.env` file.

| Setting | Effect |
| --- | --- |
| `DEMO_DATA=0` | A new database starts empty, as in production |
| `GEMINI_API_KEY` or `GROQ_API_KEY` | Interviews use that AI service. For written assistant answers, an Admin also switches them on under Administration, Settings |
| `BRAINBRIDGE_PGDATA=/some/folder` | Another place for the development database. Default: `apps/api/.pgdata` |
| `DATABASE_URL` | A PostgreSQL server of your own, for example `docker compose up -d` and then `postgresql://brainbridge:brainbridge_dev_password@localhost:5432/brainbridge` |

To start over, stop the API and delete `apps/api/.pgdata`. **That deletes everything you entered locally.**

## Faster pages on your own machine

`npm run dev` translates the code while you work and asks its server the first time each tab is opened, so it is always slower
than the finished website. To use or present BrainBridge locally rather than change it, replace terminal 2 with a
production build. The secret can be any 32 characters or more:

```bash
cd apps/web
export BACKEND_URL=http://127.0.0.1:8000 PROXY_SECRET=only-for-my-own-machine-0123456789
npm run build && npm start
```

In Windows PowerShell, the second line is `$env:BACKEND_URL="http://127.0.0.1:8000"; $env:PROXY_SECRET="only-for-my-own-machine-0123456789"`, and
the third becomes two commands. Build again after changing the website.

A `DATABASE_URL` that points to a hosted database makes local pages slower as well: each request asks it several questions
one after the other, and each answer has to travel. Leave it empty to use the database on your machine.

## If something does not work

| What you see | Reason |
| --- | --- |
| Pages load but show errors, and terminal 2 says `ECONNREFUSED 127.0.0.1:8000` | The API is not running, or uses another port. Then start the website with `BACKEND_URL=http://127.0.0.1:<port>` |
| "New workspaces cannot be created" | `NODE_ENV=production`, `VERCEL` or a remote `DATABASE_URL` is set, so the API follows the production rules. See `docs/DEPLOYMENT.md` |
| "Too many attempts" | The sign-in and sign-up limits. They end by themselves |
| Voice does not start | Speech recognition needs Chrome or Edge, and permission for the microphone |

Tests: `tests/README.md`. Deployment: `docs/DEPLOYMENT.md`.
