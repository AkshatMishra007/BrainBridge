"""Indexing works in small batches, admits failure, retries a limited number of times and never duplicates passages."""
from __future__ import annotations

import threading

import psycopg
import pytest
from test_document_retrieval import FACT, ask, upload


@pytest.fixture()
def embeddings(app):
    from app import embeddings

    return embeddings


@pytest.fixture()
def broken(embeddings, monkeypatch):
    """Indexing fails for any text containing the word 'poison' while `broken` is on."""
    real, state = embeddings.embed, {"on": True}

    def embed(texts):
        if state["on"] and any("poison" in t for t in texts):
            raise RuntimeError("embedding service unavailable")
        return real(texts)

    monkeypatch.setattr(embeddings, "embed", embed)
    return state


def add_old_documents(database, count, text=FACT):
    for n in range(count):
        database(
            """INSERT INTO documents (id, organization_id, name, type, status, size_bytes, area, text, uploaded_by)
               VALUES (%s, 'org-acme', %s, 'TXT', 'Indexed', 10, 'General', %s, 'u-theo')""",
            (f"d-old-{n}", f"old-{n}.txt", text),
        )


def run_batch(embeddings, **kwargs):
    from app.db import tx

    with tx() as conn:
        return embeddings.index_missing_documents(conn, **kwargs)


def state(database, doc_id):
    status = database("SELECT status FROM documents WHERE id = %s", (doc_id,))[0][0]
    return status, database("SELECT count(*) FROM document_chunks WHERE document_id = %s", (doc_id,))[0][0]


def make_due(database):
    database("UPDATE document_index_failures SET retry_at = now() - interval '1 second'")


def test_a_batch_has_a_limit_and_the_rest_continues_later(people, database, embeddings):
    add_old_documents(database, 12)
    assert run_batch(embeddings, limit=5) == 5
    assert run_batch(embeddings, limit=5) == 5
    assert run_batch(embeddings, limit=5) == 2
    assert run_batch(embeddings, limit=5) == 0


def test_starting_the_api_indexes_at_most_one_batch(people, database, embeddings, monkeypatch):
    from app import db

    add_old_documents(database, embeddings.BATCH_DOCUMENTS + 7)
    monkeypatch.setattr(db, "_ready", False)
    db.ensure_ready()
    left = database("SELECT count(*) FROM documents WHERE id LIKE 'd-old-%%' AND status = 'Processing'")[0][0]
    done = database("SELECT count(*) FROM documents WHERE id LIKE 'd-old-%%' AND status = 'Indexed'")[0][0]
    assert (done, left) == (embeddings.BATCH_DOCUMENTS, 7)  # the waiting ones no longer claim to be indexed


def test_a_batch_also_stops_when_its_time_is_up(people, database, embeddings):
    add_old_documents(database, 5)
    assert run_batch(embeddings, limit=5, seconds=0) == 1  # always makes some progress, then stops


def test_opening_the_documents_page_continues_the_work(people, database, embeddings):
    add_old_documents(database, 3)
    database("UPDATE documents SET status = 'Processing' WHERE id LIKE 'd-old-%%'")
    for _ in range(3):
        listing = people("theo").get("/api/documents").json()
    assert all(d["status"] == "Indexed" for d in listing if d["id"].startswith("d-old-"))


def test_failed_upload_is_not_called_indexed_and_succeeds_on_retry(people, database, embeddings, broken):
    doc = upload(people("theo"), text=f"{FACT} poison")
    assert doc["status"] == "Processing"
    assert state(database, doc["id"]) == ("Processing", 0)
    assert ask(people("theo"))["confidence"] == "Insufficient evidence"

    broken["on"] = False
    assert run_batch(embeddings) == 0  # waits before trying again
    make_due(database)
    assert run_batch(embeddings) == 1
    assert state(database, doc["id"])[0] == "Indexed"
    assert database("SELECT count(*) FROM document_index_failures") == [(0,)]
    assert "Thursday at 4pm" in ask(people("theo"))["answer"]


def test_retries_are_limited_and_end_as_failed(people, database, embeddings, broken):
    doc = upload(people("theo"), text="poison every time")
    for _ in range(10):
        make_due(database)
        run_batch(embeddings)
    assert state(database, doc["id"]) == ("Failed", 0)
    assert database("SELECT attempts FROM document_index_failures WHERE document_id = %s", (doc["id"],)) == [(embeddings.MAX_INDEX_ATTEMPTS,)]


def test_one_bad_document_does_not_stop_the_others_or_the_start(people, database, embeddings, broken, monkeypatch):
    from app import db

    add_old_documents(database, 3)
    database("UPDATE documents SET text = 'poison' WHERE id = 'd-old-1'")
    monkeypatch.setattr(db, "_ready", False)
    db.ensure_ready()
    assert [state(database, f"d-old-{n}")[0] for n in range(3)] == ["Indexed", "Processing", "Indexed"]


def test_a_failure_halfway_leaves_no_partial_passages(people, database, embeddings, monkeypatch):
    """The old passages survive when re-indexing breaks after the delete."""
    from app.db import tx

    doc = upload(people("theo"))
    before = state(database, doc["id"])
    monkeypatch.setattr(embeddings, "_literal", lambda v: "not a vector")
    with tx() as conn:
        assert embeddings.index_document(conn, doc["id"]) is False
    assert state(database, doc["id"])[1] == before[1] == 1


def test_repeating_never_duplicates_passages(people, database, embeddings):
    from app.db import tx

    doc = upload(people("theo"), text=" ".join(f"Sentence {n} about routine stock counting and shelf labels." for n in range(200)))
    count = state(database, doc["id"])[1]
    assert count > 5
    for _ in range(3):
        with tx() as conn:
            assert embeddings.index_document(conn, doc["id"]) is True
    assert state(database, doc["id"])[1] == count


def test_two_processes_share_the_work_without_duplicates(people, database, embeddings):
    add_old_documents(database, 12)
    done, errors = [], []

    def work():
        try:
            done.append(run_batch(embeddings, limit=12))
        except psycopg.Error as e:
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    run_batch(embeddings, limit=12)
    assert not errors
    assert {state(database, f"d-old-{n}") for n in range(12)} == {("Indexed", 1)}


def test_failure_records_do_not_contain_document_text(people, database, broken, caplog):
    upload(people("theo"), text="poison salary table")
    assert "salary" not in str(database("SELECT * FROM document_index_failures")) and "salary" not in caplog.text
