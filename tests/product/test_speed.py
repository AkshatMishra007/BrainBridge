"""Lists must not ask the database once per row, and requests share connections without sharing anything else."""
import threading

import psycopg
import pytest


@pytest.fixture()
def statements(monkeypatch):
    """Counts what is sent to the database."""
    sent, execute = [], psycopg.Connection.execute
    monkeypatch.setattr(psycopg.Connection, "execute", lambda self, sql, *a, **k: sent.append(sql) or execute(self, sql, *a, **k))
    return sent


@pytest.fixture()
def opened(monkeypatch):
    calls, connect = [], psycopg.connect
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: calls.append(a) or connect(*a, **k))
    return calls


def fill(database, first, last):
    for n in range(first, last):
        database("INSERT INTO knowledge_items (id, organization_id, title, type, description, area, owner_id, status, confidentiality) VALUES (%s, 'org-acme', %s, 'SOP', 'd', 'Bulk', %s, 'Review', %s)",
                 (f"k-bulk{n}", f"Bulk {n}", ["u-theo", "u-maya", None][n % 3], ["Internal", "Restricted"][n % 2]))
        database("INSERT INTO knowledge_versions (knowledge_item_id, version, description, edited_by) VALUES (%s, 1, 'd', 'u-luis')", (f"k-bulk{n}",))
        database("INSERT INTO documents (id, organization_id, name, type, status, size_bytes, area, text, uploaded_by) VALUES (%s, 'org-acme', 'f.txt', 'TXT', 'Failed', 1, 'Bulk', '', 'u-theo')", (f"d-bulk{n}",))
        database("INSERT INTO document_links (document_id, knowledge_item_id) VALUES (%s, %s)", (f"d-bulk{n}", f"k-bulk{n}"))
        database("INSERT INTO transfer_plans (id, organization_id, title, area, owner_id, successor_id, status) VALUES (%s, 'org-acme', 'Bulk', %s, 'u-maya', 'u-samira', 'Planned')", (f"t-bulk{n}", f"Bulk {n}"))
        database("INSERT INTO transfer_tasks (id, transfer_plan_id, position, title, status, knowledge_item_id) VALUES (%s, %s, 0, 'x', 'Pending', %s)", (f"tt-bulk{n}", f"t-bulk{n}", f"k-bulk{n}"))
        database("INSERT INTO interviews (id, organization_id, user_id, area, topic, mode, status, provider) VALUES (%s, 'org-acme', 'u-theo', 'Bulk', 'x', 'text', 'In Progress', 'x')", (f"i-bulk{n}",))


@pytest.mark.parametrize("who", ["marcus", "theo", "samira"])
def test_long_lists_need_no_more_queries_than_short_ones(people, database, statements, who):
    person = people(who)
    pages = ["/api/knowledge", "/api/documents", "/api/transfers", "/api/interviews", "/api/risks", "/api/tasks", "/api/dashboard/summary", "/api/activity"]

    def count():
        out = {}
        for page in pages:
            person.get(page)  # the first visit may index documents
            statements.clear()
            assert person.get(page).status_code == 200
            out[page] = len(statements)
        return out

    try:
        fill(database, 0, 3)
        few = count()
        fill(database, 3, 30)
        assert count() == few and max(few.values()) <= 12
    finally:
        for table in ("transfer_plans", "interviews", "documents", "knowledge_items"):
            database(f"DELETE FROM {table} WHERE id LIKE %s", ("%-bulk%",))


def test_requests_use_connections_again(people, opened):
    theo = people("theo")
    theo.get("/api/risks")
    opened.clear()
    for _ in range(5):
        assert theo.get("/api/knowledge").status_code == theo.get("/api/transfers").status_code == 200
    assert opened == []


def test_a_connection_that_the_database_closed_is_replaced(people, database):
    """A restart, or a database that goes to sleep. Only idle connections are lost, so nobody notices."""
    from app import db

    theo = people("theo")
    assert theo.get("/api/risks").status_code == 200
    database("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
    db._idle[:] = [(since - db.CHECK_AFTER - 1, url, conn) for since, url, conn in db._idle]
    assert theo.get("/api/risks").status_code == 200


def test_after_a_failure_the_next_request_starts_clean(app, people):
    from app import db

    people(None)
    with pytest.raises(psycopg.errors.UndefinedTable), db.tx() as conn:
        conn.execute("UPDATE organizations SET name = 'half done' WHERE id = 'org-acme'")
        conn.execute("SELECT * FROM does_not_exist")
    with pytest.raises(ZeroDivisionError), db.read():
        1 / 0
    with db.tx() as conn:
        assert not conn.autocommit and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE and "bb_names" not in conn.__dict__
        assert db.one(conn, "SELECT name FROM organizations WHERE id = 'org-acme'")["name"] == "Acme Payments"


def test_two_requests_at_once_never_share_a_connection(app, people):
    from app import db

    people(None)
    used, at_once = [], threading.Barrier(15)

    def request():
        with db.tx() as conn:
            used.append(id(conn))
            at_once.wait(20)

    threads = [threading.Thread(target=request) for _ in range(15)]  # more than are kept: nobody has to wait
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(set(used)) == 15 and len(db._idle) <= db.KEEP


def test_a_changed_name_shows_at_once(people):
    theo = people("theo")
    assert "Maya Chen" in theo.get("/api/knowledge").text
    people("priya").patch("/api/users/u-maya", json={"name": "Maya Renamed"})
    assert "Maya Renamed" in theo.get("/api/knowledge").text and "Maya Chen" not in theo.get("/api/knowledge").text
