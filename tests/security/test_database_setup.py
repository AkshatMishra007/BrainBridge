"""There is one way to create the database: the API applies apps/api/app/schema.sql when it starts."""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def start_api(app, monkeypatch):
    """Runs the API's start-up step against another database."""
    from app import db

    def start(url: str):
        monkeypatch.setattr(db, "_url", url)
        monkeypatch.setattr(db, "_ready", False)
        db.ensure_ready()

    return start


def tables(url):
    with psycopg.connect(url) as conn:
        return {r[0] for r in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def test_empty_database_is_set_up_with_demo_data(make_database, start_api):
    url = make_database()
    start_api(url)
    assert {"organizations", "knowledge_items", "document_chunks", "login_attempts", "revoked_sessions"} <= tables(url)
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM organizations").fetchone()[0] == 2


def test_starting_again_keeps_existing_data(make_database, start_api):
    url = make_database()
    start_api(url)
    with psycopg.connect(url) as conn:
        conn.execute("UPDATE organizations SET name = 'Renamed' WHERE id = 'org-acme'")
        conn.execute("DELETE FROM knowledge_items WHERE id = 'k-1'")
    start_api(url)
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT name FROM organizations WHERE id = 'org-acme'").fetchone()[0] == "Renamed"
        assert conn.execute("SELECT count(*) FROM knowledge_items WHERE id = 'k-1'").fetchone()[0] == 0


def test_planned_schema_gives_a_clear_error_and_is_left_alone(make_database, start_api):
    from app.db import DatabaseSetupError

    url = make_database()
    with psycopg.connect(url) as conn:
        sql = (ROOT / "database/migrations/001_initial_schema.sql").read_text(encoding="utf8")
        # These two extensions are not needed by the tables and are missing from the embedded test server.
        conn.execute(re.sub(r'CREATE EXTENSION IF NOT EXISTS "(uuid-ossp|pgcrypto)";', "", sql))
    before = tables(url)
    with pytest.raises(DatabaseSetupError, match="planned schema"):
        start_api(url)
    assert tables(url) == before


def test_unreachable_database_gives_a_clear_error_without_the_password(start_api):
    from app.db import DatabaseSetupError

    with pytest.raises(DatabaseSetupError) as err:
        start_api("postgresql://someone:s3cret-pw@127.0.0.1:1/brainbridge?connect_timeout=2")
    assert "DATABASE_URL" in str(err.value) and "127.0.0.1" in str(err.value)
    assert "s3cret-pw" not in str(err.value)


@pytest.mark.parametrize("path", ["docker-compose.yml", "infrastructure/docker/docker-compose.yml"])
def test_docker_does_not_load_the_planned_schema(path):
    active = "\n".join(line for line in (ROOT / path).read_text(encoding="utf8").splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"docker-entrypoint-initdb\.d", active)


# ------------------------------------------------------------------ starting while others are writing


@pytest.fixture()
def start_again(app, monkeypatch):
    """Starts the set-up in the background, as another copy of the API would."""
    from app import db

    def run():
        monkeypatch.setattr(db, "_ready", False)
        failure: list = []

        def work():
            try:
                db.ensure_ready()
            except Exception as e:  # handed over to the test
                failure.append(e)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        return thread, failure

    return run


def test_starting_on_an_up_to_date_database_does_not_wait_for_writers(people, start_again):
    """Before: every start locked all tables against writing, one after another, and could end in a deadlock."""
    people("priya")
    with psycopg.connect(os.environ["DATABASE_URL"]) as writer:
        writer.execute("UPDATE documents SET updated_at = now()")
        writer.execute("UPDATE organizations SET name = name")
        thread, failure = start_again()
        thread.join(10)
        assert not thread.is_alive() and not failure
        writer.rollback()


def test_a_deadlock_with_a_writer_during_an_update_is_overcome(people, start_again, database):
    people("priya")
    database("DROP INDEX audit_org_time_idx")  # the last statement of schema.sql, so the update takes every lock before it
    writer = psycopg.connect(os.environ["DATABASE_URL"])
    writer.execute("LOCK TABLE audit_events IN ROW EXCLUSIVE MODE")
    thread, failure = start_again()
    for _ in range(100):
        if database("SELECT 1 FROM pg_locks WHERE NOT granted AND relation = 'audit_events'::regclass"):
            break
        time.sleep(0.05)
    try:
        writer.execute("UPDATE organizations SET name = name")  # waits for the update, which waits for this writer
    except psycopg.errors.DeadlockDetected:
        pass
    writer.rollback()
    writer.close()
    thread.join(20)
    assert not thread.is_alive() and not failure
    assert database("SELECT 1 FROM pg_indexes WHERE indexname = 'audit_org_time_idx'")


@pytest.mark.parametrize("damage", ["DROP INDEX login_attempts_window_idx", "DROP TABLE revoked_sessions", "ALTER TABLE audit_events DROP COLUMN template, DROP COLUMN refs",
                                    "ALTER TABLE transfer_tasks DROP COLUMN knowledge_item_id"])
def test_anything_missing_is_added_at_the_next_start(people, start_again, damage):
    from app import db

    people("priya")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute(damage)
    with db.connect() as conn:
        assert not db._is_up_to_date(conn)
    thread, failure = start_again()
    thread.join(20)
    assert not thread.is_alive() and not failure
    with db.connect() as conn:
        assert db._is_up_to_date(conn)


def test_the_check_knows_everything_schema_sql_creates():
    from app import db

    assert len(db._RELATIONS) == db._STATEMENTS.count("IF NOT EXISTS") - db._STATEMENTS.count("CREATE EXTENSION") - db._STATEMENTS.count("IF NOT EXISTS (")
    assert len(db._COLUMNS) == db._STATEMENTS.count("ADD COLUMN") == 7
