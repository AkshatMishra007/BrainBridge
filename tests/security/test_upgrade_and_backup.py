"""Updating a database of the original version, failed starts, and restoring a backup. Uses real databases and pg_dump."""
from __future__ import annotations

import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from test_database_setup import start_api  # noqa: F401  (fixture)

ORIGINAL = (Path(__file__).parent / "fixtures/original_schema.sql").read_text(encoding="utf8")
TABLES = ["organizations", "users", "knowledge_items", "documents", "document_links", "transfer_plans", "transfer_tasks", "audit_events"]


def fill(conn):
    """A customer's data, as the original version stored it."""
    conn.execute(ORIGINAL)
    conn.execute("INSERT INTO organizations (id, name) VALUES ('org-real', 'Real Company')")
    for uid, role in (("u-ann", "Admin"), ("u-ben", "Employee"), ("u-cat", "Successor")):
        conn.execute("INSERT INTO users (id, organization_id, name, email, role, password_hash) VALUES (%s, 'org-real', %s, %s, %s, 'scrypt$aa$bb')", (uid, uid, f"{uid}@real.test", role))
    for kid, level in (("k-open", "Internal"), ("k-secret", "Restricted")):
        conn.execute(
            """INSERT INTO knowledge_items (id, organization_id, title, type, area, owner_id, status, confidentiality, coverage, description, source)
               VALUES (%s, 'org-real', %s, 'Procedure', 'Area', 'u-ben', 'Verified', %s, 80, 'A description', 'Interview')""", (kid, f"Title of {kid}", level))
    conn.execute("INSERT INTO documents (id, organization_id, name, type, status, size_bytes, area, text, uploaded_by) VALUES ('d-1', 'org-real', 'a.txt', 'TXT', 'Indexed', 5, 'Area', 'words in a file', 'u-ben')")
    conn.execute("INSERT INTO document_links (document_id, knowledge_item_id) VALUES ('d-1', 'k-open')")
    conn.execute("INSERT INTO transfer_plans (id, organization_id, title, area, owner_id, successor_id, status, due) VALUES ('t-1', 'org-real', 'Plan', 'Area', 'u-ben', 'u-cat', 'Planned', now())")
    for n, title in enumerate(("Kick-off", 'Study and explain "Title of k-secret"')):
        conn.execute("INSERT INTO transfer_tasks (id, transfer_plan_id, position, title, status) VALUES (%s, 't-1', %s, %s, 'Pending')", (f"tt-{n}", n, title))
    conn.execute("INSERT INTO audit_events (id, organization_id, action, detail) VALUES ('a-1', 'org-real', 'Marked outdated', 'Title of k-secret needs re-verification')")


def columns(url):
    with psycopg.connect(url) as conn:
        return {t: [r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s ORDER BY 1", (t,))] for t in TABLES}


def content(url, cols):
    skip = {("documents", "status")}  # meant to change: old files are indexed again
    with psycopg.connect(url) as conn:
        return {t: sorted(map(str, conn.execute(f"SELECT {', '.join(c for c in cs if (t, c) not in skip)} FROM {t}").fetchall())) for t, cs in cols.items()}


def test_updating_an_original_database_keeps_everything(make_database, start_api):  # noqa: F811
    url = make_database()
    with psycopg.connect(url) as conn:
        fill(conn)
    cols = columns(url)
    before = content(url, cols)
    for _ in range(3):  # and starting again changes nothing more
        start_api(url)
        assert content(url, cols) == before
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT knowledge_item_id FROM transfer_tasks ORDER BY position").fetchall() == [(None,), ("k-secret",)]
        assert conn.execute("SELECT count(*) FROM pending_signups").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM organizations").fetchone() == (1,)  # no demo data beside real data


def test_several_servers_updating_at_the_same_moment(make_database, app, monkeypatch):
    from app import db

    url = make_database()
    with psycopg.connect(url) as conn:
        fill(conn)
    cols = columns(url)
    before = content(url, cols)
    monkeypatch.setattr(db, "_url", url)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: db._set_up(), range(6)))
    assert content(url, cols) == before and len(before["users"]) == 3
    with db.connect() as conn:
        assert db._is_up_to_date(conn)


def test_a_failed_start_changes_nothing_and_the_next_one_works(make_database, start_api, monkeypatch):  # noqa: F811
    from app import db

    url = make_database()
    with pytest.raises(db.DatabaseSetupError, match="Could not connect"):
        start_api("postgresql://u:p@127.0.0.1:1/none")
    good = db._SCHEMA
    monkeypatch.setattr(db, "_SCHEMA", good + "\nCREATE TABLE broken (id nonsense);")
    with pytest.raises(db.DatabaseSetupError, match="Nothing was changed"):
        start_api(url)
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'").fetchone() == (0,)
    monkeypatch.setattr(db, "_SCHEMA", good)
    start_api(url)
    with db.connect() as conn:
        assert db._is_up_to_date(conn)


def tool(name: str) -> str:
    """From PATH, or the one that comes with the embedded test server."""
    found = shutil.which(name)
    if not os.environ.get("TEST_DATABASE_URL") or not found:
        import pgserver

        found = str(Path(pgserver.__file__).parent / "pginstall/bin" / name)
    return found


def test_backup_and_restore_into_an_empty_database(make_database, start_api, tmp_path):  # noqa: F811
    """The commands from docs/DEPLOYMENT.md."""
    url, restored = make_database(), make_database()
    with psycopg.connect(url) as conn:
        fill(conn)
    start_api(url)
    cols = columns(url)
    before, dump = content(url, cols), tmp_path / "backup.dump"
    subprocess.run([tool("pg_dump"), "--format=custom", "--no-owner", f"--file={dump}", url], check=True)
    assert "TABLE DATA" in subprocess.run([tool("pg_restore"), "--list", str(dump)], check=True, capture_output=True, text=True).stdout
    with psycopg.connect(url) as conn:
        conn.execute("DELETE FROM organizations")  # the accident
    subprocess.run([tool("pg_restore"), "--no-owner", "--exit-on-error", f"--dbname={restored}", str(dump)], check=True)
    assert content(restored, cols) == before
    start_api(restored)  # the application works with it and changes nothing
    assert content(restored, cols) == before
