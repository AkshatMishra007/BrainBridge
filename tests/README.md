# Running the tests

Needs Python 3.12, Node.js 22 and, for step 5, Docker. The commands are for bash (Linux, macOS, Git Bash or WSL) and start
from the repository root. The first installation and the website build need internet access (packages and Google Fonts).
No API keys or real accounts are used. **Never point these tests at a real database or a live site: they reset data.**

## 1. Python tests: security and product

```bash
python3.12 -m venv .venv && source .venv/bin/activate     # Windows: source .venv/Scripts/activate
pip install -r apps/api/requirements-dev.txt
python -m pytest tests                                    # tests/browser is skipped here, see step 4
```

They create their own throwaway databases with an embedded PostgreSQL. To use a server of your own instead, set
`TEST_DATABASE_URL` (its user must be allowed to create databases, and pgvector must be installed). `DATABASE_URL` is never
used. Two API processes, a small mail server and `pg_dump` are started by the tests that need them.

## 2. Website

One secret for all following steps. Set it in every terminal you use.

```bash
export PROXY_SECRET=0123456789abcdef0123456789abcdef                                 # any 32 characters, for tests only
cd apps/web && npm ci && npx tsc --noEmit
BACKEND_URL=http://127.0.0.1:8000 npx next build
cd ../..
node --test tests/security/backend-url.test.mjs           # two tests are skipped here, see step 6
```

## 3. API and website together

Use a separate terminal for each program, and keep both running for the tests.

```bash
cd apps/api && uvicorn index:app --port 8000                                         # terminal 1, embedded database
cd apps/web && BACKEND_URL=http://127.0.0.1:8000 npx next start -p 3000              # terminal 2
```

```bash
BASE_URL=http://localhost:8000 node --test tests/e2e/e2e-api.test.mjs                # the API directly
BASE_URL=http://localhost:3000 node --test tests/e2e/e2e-api.test.mjs                # through the website
BASE_URL=http://localhost:3000 node --test tests/security/restricted-titles.test.mjs
```

The first file signs up and reads the confirmation email from `apps/api/.outbox`. Every run counts as two sign-ups, so after
about ten runs in an hour the limit answers with 429. That is the limit working. Wait, or start with a new database.

## 4. Hosted mode

Stop both programs and start them again with these settings. They imitate two Vercel projects on your machine. The mail
server accepts every email and saves it as a file; nothing is really sent. `APP_URL` must be a public address here, as in
production; the tests read the link from the file and never open it.

```bash
python tests/security/smtp_stub.py 2525 /tmp/bb-mail                                 # terminal 1
cd apps/api && VERCEL=1 DEMO_DATA=1 AUTH_SECRET=$PROXY_SECRET SMTP_HOST=127.0.0.1 SMTP_PORT=2525 MAIL_FROM=no-reply@bb.example \
  APP_URL=https://bb.example uvicorn index:app --port 8000                           # terminal 2
cd apps/web && VERCEL=1 BACKEND_URL=http://127.0.0.1:8000 npx next start -p 3000     # terminal 3
```

```bash
export MAIL_OUTBOX=/tmp/bb-mail
PROXY_TEST=1 API_URL=http://localhost:8000 BASE_URL=http://localhost:3000 node --test tests/security/login-proxy.test.mjs
```

The second and third test command of step 3 work here as well. The first does not: in production the API refuses direct sign-ins.

**The journeys of a new organization, in a browser.** `pip install playwright && playwright install chromium`. Start the three programs of
this step again, but the API **without `DEMO_DATA=1` and with an empty database** (for example `BRAINBRIDGE_PGDATA=$(mktemp -d)`),
and delete `/tmp/bb-mail` first. `SCREENSHOTS=<folder>` saves pictures.

```bash
BASE_URL=http://localhost:3000 MAIL_OUTBOX=/tmp/bb-mail python -m pytest tests/browser/test_journeys.py
```

**Switching between tabs.** Needs the demo people, so use the two programs from `docs/LOCAL_SETUP.md`, with either `npm run dev` or a build:

```bash
BASE_URL=http://localhost:3000 python -m pytest tests/browser/test_navigation.py
```

## 5. Docker database, older built-in API and updates

**Docker:** start the database, start the API on it, and repeat the first and third test command of step 3 against port 8000.
Do the same with `-f infrastructure/docker/docker-compose.yml`. Both use the same container name, so run one at a time.

```bash
docker compose up -d
cd apps/api && DATABASE_URL=postgresql://brainbridge:brainbridge_dev_password@localhost:5432/brainbridge uvicorn index:app --port 8000
```

**Older built-in API (development only):** `cd apps/web && BUILTIN_API=1 BRAINBRIDGE_DATA_FILE=/tmp/bb-dev.json npx next dev -p 3000`,
then the last two test commands of step 3.

**Update of an existing database:** `test_upgrade_and_backup.py` does this from the original tables. By hand: start the earlier
version of the API (for example from `git worktree add ../before <commit>`) with a `DATABASE_URL` of its own, use it, stop it,
start this version with the same `DATABASE_URL`, and run step 3 against it.

## 6. Every request reaches the API, and browsers get no secret

```bash
export BACKEND_URL=http://127.0.0.1:8099                                             # port 8099 must be free: the test listens there
cd apps/web && npx next build && npx next start -p 3099                              # keep running
```

```bash
ROUTING_TEST=1 STUB_PORT=8099 BASE_URL=http://127.0.0.1:3099 node --test tests/security/backend-url.test.mjs
```
