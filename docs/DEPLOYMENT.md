# Deployment

```
visitor -> website (Vercel project, apps/web) -> BACKEND_URL -> API (Vercel project, apps/api) -> PostgreSQL (Neon)
```

Browsers only talk to the website. It passes every `/api` request on and signs the visitor's address on sign-in and
sign-up requests. In production the API refuses those requests without that signature.

| Way of running it | Supported | Needs |
| --- | --- | --- |
| On a developer's machine | Yes | Nothing |
| Two Vercel projects and a hosted database | Yes, this is the intended one | Everything below |
| Own servers | Yes, with a reverse proxy in front of the website that adds the visitor's address to `x-forwarded-for` | Everything below, and `NODE_ENV=production` for the API |
| The API alone, without the website | No | |

## Environment variables

Set each one for **Production** and for **Preview**. Preview builds follow the same rules as production. Secrets are never
given a name that starts with `NEXT_PUBLIC_`, because such values are sent to browsers.

| Variable | API project | Website project | Value |
| --- | --- | --- | --- |
| `AUTH_SECRET` | Required | No | 32 or more random characters: `openssl rand -hex 32` |
| `PROXY_SECRET` | Required | Required, **the same value** | 32 or more random characters |
| `DATABASE_URL` (or `POSTGRES_URL`) | Required | No | Preview: a branch or copy, never the production database |
| `BACKEND_URL` | No | Required | Address of the API: Preview -> preview API, Production -> production API |
| `APP_URL` | For email | No | Public address of the website with `https://`. Used for links in emails. Production refuses `http://`, `localhost`, and private or internal addresses |
| `SMTP_HOST`, `SMTP_PORT` | For email | No | From your email provider. Port 587 or 465; Vercel blocks 25 |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | If the provider asks for them | No | From your email provider |
| `MAIL_FROM` | For email | No | A sender the provider allows, for example `BrainBridge <no-reply@your-domain>` |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Optional | No | Interview answers are then sent to that provider, unless an Admin switches it off for the organization. Assistant answers are written by it only where an Admin switches that on |
| `DEMO_DATA` | Optional | No | `1` puts the demo workspaces into a new database. **Their password is public.** Without it, production starts empty |
| `BLOB_READ_WRITE_TOKEN` | Only to keep old sessions of a site that never had `AUTH_SECRET` | No | |

Use different secrets for Preview and Production. Within each environment, `PROXY_SECRET` must match in both projects.

In both projects also turn on **Enable access to System Environment Variables**, which sets `VERCEL=1`. Root directories:
`apps/api` and `apps/web`.

### What happens if something is missing

| Missing or wrong | Result |
| --- | --- |
| `AUTH_SECRET` or `PROXY_SECRET` in the API | Nothing works. Status 503, and the log names the setting |
| `BACKEND_URL` or `PROXY_SECRET` in the website | The build stops and names the setting |
| `PROXY_SECRET` differs between the projects | Nobody can sign in. Status 403, and the API's log says why |
| `SMTP_HOST`, `MAIL_FROM` or `APP_URL` | Sign-up, invitations and forgotten passwords are closed, with status 503, and the log names the setting. Existing people can work, and an Admin can add people with an initial password |

No answer or log contains the value of a secret.

### On a developer's machine

See `docs/LOCAL_SETUP.md`. Nothing is required. The API uses an embedded database, and each email is saved as a text file in `apps/api/.outbox`; the
API's terminal shows where. A database on another machine makes the API behave as in production.

## The first Admin, and the demo workspaces

With email set up, the first person creates the organization on the website. Without it, run this once on a machine that can
reach the database, with `DATABASE_URL`, `AUTH_SECRET` and `PROXY_SECRET` set as in the API project:

```bash
cd apps/api && python -m app.manage create-workspace --organization "Your company" --name "Your Name" --email you@company.com
```

It asks for the password. Databases from before this version contain the demo workspaces. They keep working after an update,
and the API's log reminds you of them at each start. Whoever knows the password from `docs/DEMO.md` can sign in to them, but sees nothing of
other organizations. To remove them: `python -m app.manage remove-demo`. **That deletes both demo workspaces for good.**

## Limits that come from the host

- **Put the API and the database in the same region.** A page needs about 5 to 10 answers from the database in a row. At 1 ms each nobody
  notices; at 80 ms that is most of a second. On Vercel, the API project's function region is under Settings, Functions; choose the
  one closest to the Neon project's region.

- **Uploads:** Vercel refuses requests above 4.5 MB, so there the API accepts files up to 3 MB and the website says so. On
  your own servers it is 20 MB. Allow requests of 30 MB in a reverse proxy.
- **Files are stored in PostgreSQL**, next to their text, so a database backup contains them and they follow the same
  permissions. Watch the size of the database if people upload a lot.
- **Slow AI services:** an answer can take up to about 50 seconds when one service fails and the other steps in. Give the API project a maximum duration of 60 seconds.
- **No worker, queue or Redis is needed.** Documents are indexed during the upload; what is left over is indexed by the next visits
  to the documents page. Overdue reviews are worked out when they are shown.

## Vercel previews

Vercel can protect preview deployments with a sign-in of its own (project settings, Deployment Protection; Standard
Protection covers every preview). The website cannot pass that sign-in, so it cannot reach a protected preview API. Either exempt the preview address of the **API project** in its Deployment Protection
settings, or turn the protection off for previews of that project. The API still has its own protection. Leave the website's
preview protected if you like.

## First deployment

1. Back up the database (below), or create a Neon branch.
2. Set the variables for Preview and deploy **both** projects as previews. The Preview database must be a copy: the first
   start adds tables.
3. Check on the preview website:
   - `/api/healthz` shows `"storage": "postgresql"`.
   - Signing in and out works, and a wrong password six times on one network does not stop another network.
   - Signing up sends an email that arrives, and the link in it works. So do an invitation and a forgotten password.
   - Uploading a PDF shows "Indexed", and downloading it returns the same file.
   - Calling the API's own address at `/api/auth/login` gives 403.
   - The API's log contains no line about `PROXY_SECRET` or `AUTH_SECRET`.
4. Set the variables for Production and deploy the API first, then the website, one right after the other. Between the two,
   nobody can sign in, but people who are signed in can keep working.

## Backup and restore

```bash
pg_dump --format=custom --no-owner --file=before-update.dump "$DATABASE_URL"
pg_restore --list before-update.dump                                                  # can it be read?
pg_restore --no-owner --exit-on-error --dbname="$NEW_DATABASE_URL" before-update.dump # into a new, empty database
```

Going back to an earlier version needs no restore. See `database/README.md`, also for what is lost while an earlier version
runs. There is no down-migration.
