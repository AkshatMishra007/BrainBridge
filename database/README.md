# Database

## What the application uses

The API sets up its own database. When it starts, `apps/api/app/db.py` applies **`apps/api/app/schema.sql`** and,
if there are no organizations yet, adds the demo data from `apps/api/app/seed.py` (in production only with `DEMO_DATA=1`). There is no other setup step.
Starting again is safe: existing tables and rows are kept.

This is the same everywhere:

| Where | Database |
| --- | --- |
| Local, `DATABASE_URL` not set | Embedded PostgreSQL (`pgserver`) in `apps/api/.pgdata` |
| Local with Docker | `docker compose up -d` starts an empty PostgreSQL 16 with pgvector; then start the API with the `DATABASE_URL` from `.env.example` |
| Hosted | Any PostgreSQL with pgvector, through `DATABASE_URL` |

## What `migrations/` is

`migrations/001_initial_schema.sql` and `002_seed_data.sql` hold the **planned** 22-table design (UUID keys, teams,
knowledge areas, risk history, subscriptions). The application does **not** use them. They are kept as the target for a
later migration.

The two designs cannot share a database. They use the same names for 12 tables, with different columns: for example,
the application stores a knowledge area as text in `knowledge_items.area`, while the planned design has a `knowledge_areas`
table and `knowledge_items.area_id`. Docker used to load the planned files first, and the API then failed with
`column "area" does not exist`. The compose files no longer load them.

Moving to the planned design needs a real data migration and changes to every query. That is separate work.

## If the API says the database "was created from the planned schema"

Your Docker volume was created before this change. The API stops without touching it. Either:

- point `DATABASE_URL` at another, empty database on the same server:
  `docker exec brainbridge-postgres createdb -U brainbridge brainbridge_app`, then use `/brainbridge_app` in `DATABASE_URL`; or
- if nothing in that volume matters to you, remove it yourself with `docker compose down -v` and start again.
  **This permanently deletes everything in that volume.**

## Updating and going back

The API updates its tables itself when it starts: it adds what is missing and keeps existing rows. **There is no
down-migration**, and nothing here undoes a schema change automatically.

Before an update:

1. **Back up the database**, and check that the backup can be read:
   `pg_dump --format=custom --no-owner --file=before-update.dump "$DATABASE_URL"`, then `pg_restore --list before-update.dump`.
   `pg_dump` must be at least as new as the server.
   On Neon, creating a branch does the same job.
2. **Deploy to a preview** that uses a copy of the database (for example that Neon branch), never the live one: the first
   start changes the tables.

If the new version has to be taken back:

1. **Go back to the earlier code and leave the database as it is.** The added tables and columns are ignored by earlier
   versions. This is the normal way back and loses nothing.
2. Until you update again, the protections of the newer version are off. For example, Restricted titles can show up again,
   signing out or changing the password does not end a copied session, **deactivated people can sign in again**, and new
   accounts are created without confirming the email address. Delete the accounts of people who must stay out.
3. **Restore the backup only if the data itself is damaged or the earlier code cannot work with it.** Restoring loses
   everything written since the backup. Restore into a new, empty database, check it, and then change `DATABASE_URL`:
   `pg_restore --no-owner --exit-on-error --dbname="$NEW_DATABASE_URL" before-update.dump`. Keep the old database until you are sure.

Never use `docker compose down -v`, `DROP` or the demo reset as a way back. They delete data.
