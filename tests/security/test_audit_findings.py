"""Defects found by attacking the third patch. Each test failed on that version."""
from __future__ import annotations

import base64
import io
import json
import logging
import zipfile
import zlib

import pytest
from fastapi.testclient import TestClient

TITLE = "Payroll export credentials"
OUTSIDERS = ["samira", "theo", "helen"]


# ------------------------------------------------------------------ Restricted knowledge


@pytest.mark.parametrize("title", ['Study and explain "Payroll export credentials rotation"', "Close gap: Payroll vault path"])
def test_task_without_a_reference_is_hidden_even_before_the_next_start(people, database, title):
    """During a roll-out or after a rollback an older server can still write such tasks while the new one is running."""
    t = people("dana").post("/api/transfers", json={"title": "x", "ownerId": "u-maya", "successorId": "u-samira", "area": "Finance operations"}).json()
    database("INSERT INTO transfer_tasks (id, transfer_plan_id, position, title, status, evidence) VALUES ('late', %s, 99, %s, 'Pending', 'Payroll')", (t["id"], title))
    for name in OUTSIDERS:
        assert "Payroll" not in people(name).get("/api/transfers").text
    assert "Payroll" in people("marcus").get("/api/transfers").text
    res = people("samira").patch(f"/api/transfers/{t['id']}/tasks/late", json={"status": "Completed"})
    assert res.status_code == 404 and "Payroll" not in res.text  # to her it does not exist
    assert "Payroll" not in people("samira").get("/api/activity").text


def test_risk_page_does_not_name_an_area_with_only_restricted_items(people, database):
    database("UPDATE knowledge_items SET area = 'Project Falcon merger' WHERE id = 'k-9'")
    for name in OUTSIDERS:
        shown = people(name).get("/api/risks")
        # HR sees every area, others the areas they are part of (see risks_for in routers/risk.py)
        assert "Falcon" not in shown.text and len(shown.json()) >= (4 if name == "helen" else 1)
    for name in ("maya", "marcus", "dana", "priya"):
        assert "Falcon" in people(name).get("/api/risks").text


# ------------------------------------------------------------------ secrets


@pytest.fixture()
def no_secret(app, monkeypatch):
    for key in ("AUTH_SECRET", "BLOB_READ_WRITE_TOKEN", "VERCEL"):
        monkeypatch.delenv(key, raising=False)


@pytest.mark.parametrize("url", ["postgresql://u:p@db.hosted.example/db", "postgresql://u:p@10.1.2.3:5432/db", "host=db.example.com dbname=x"])
def test_the_public_default_secret_is_refused_with_a_remote_database(no_secret, monkeypatch, url):
    """It is printed in the source code, so anyone could sign themselves in as an Admin."""
    from app import security

    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(RuntimeError, match="AUTH_SECRET"):
        security.create_session_token("u-priya")


@pytest.mark.parametrize("url", ["postgresql://u:p@localhost:5432/db", "postgresql://u:p@127.0.0.1/db", "postgresql:///db?host=/tmp", None])
def test_local_development_still_works_without_a_secret_but_warns(no_secret, monkeypatch, caplog, url):
    from app import login_guard, security

    monkeypatch.setenv("DATABASE_URL", url) if url else monkeypatch.delenv("DATABASE_URL", raising=False)
    assert security.read_session_token(security.create_session_token("u-priya")) == "u-priya"
    login_guard.check_configuration()
    assert "AUTH_SECRET" in caplog.text


def test_short_secrets_are_reported_and_a_short_proxy_secret_is_not_used(app, monkeypatch, caplog):
    from app import login_guard, security, visitor_address

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("AUTH_SECRET", "short")
    monkeypatch.setenv("PROXY_SECRET", "b")
    login_guard.check_configuration()
    assert "AUTH_SECRET is shorter" in caplog.text and "PROXY_SECRET is shorter" in caplog.text
    with pytest.raises(security.ConfigurationError, match="PROXY_SECRET is too short"):  # production stops instead of ignoring it
        visitor_address.proxy_secret()
    monkeypatch.setenv("PROXY_SECRET", "x" * 32)
    assert visitor_address.proxy_secret() == "x" * 32
    assert "short'" not in caplog.text  # the values themselves are never logged


def test_unsigned_hosted_sign_ins_leave_one_hint_in_the_log(app, people, monkeypatch, caplog):
    """The usual cause is a PROXY_SECRET that is missing or different in the website project."""
    from app import visitor_address

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("PROXY_SECRET", "x" * 32)
    monkeypatch.setattr(visitor_address, "_hint_given", False)
    caplog.set_level(logging.WARNING)
    for _ in range(3):
        TestClient(app, base_url="https://testserver").post("/api/auth/login", json={"email": "a@b.cd", "password": "x"}, headers={"x-forwarded-for": "192.0.2.1"})
    assert caplog.text.count("without a valid signature from the website") == 1


# ------------------------------------------------------------------ input handling


def test_characters_the_database_cannot_store_are_a_client_error(people):
    samira = people("samira")
    for res in (
        people(None).post("/api/auth/login", json={"email": "a\u0000@x.test", "password": "x"}),
        samira.post("/api/assistant/ask", json={"question": "a\u0000b"}),
        samira.get("/api/knowledge?query=%00"),
        samira.post("/api/documents", json={"name": "a.txt", "text": "a\u0000b"}),
    ):
        assert res.status_code == 400 and set(res.json()) == {"error"}


def test_upload_limit_uses_the_real_size_not_the_declared_one(people):
    big = base64.b64encode(b"a " * 11_000_000).decode()
    assert people("theo").post("/api/documents", json={"name": "big.txt", "base64": big, "sizeBytes": 1}).status_code == 413
    assert people("theo").post("/api/documents", json={"name": "big.txt", "text": "a " * 11_000_000, "sizeBytes": 1}).status_code == 413


def test_small_files_that_unpack_to_huge_ones_are_not_read(people):
    word = io.BytesIO()
    with zipfile.ZipFile(word, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "<w:t>" + "a " * 30_000_000 + "</w:t>")
    stream = zlib.compress(b"(a) Tj " * 9_000_000)
    pdf = b"<< /FlateDecode >> stream\n" + stream + b"\nendstream"
    for name, data in (("bomb.docx", word.getvalue()), ("bomb.pdf", pdf)):
        res = people("theo").post("/api/documents", json={"name": name, "base64": base64.b64encode(data).decode(), "sizeBytes": 1})
        assert res.status_code == 201 and res.json()["status"] == "Failed", name


def test_ordinary_word_and_pdf_files_are_still_read(people):
    word = io.BytesIO()
    with zipfile.ZipFile(word, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "<w:p><w:t>Quokka schedule</w:t></w:p>")
    pdf = b"<< /FlateDecode >> stream\n" + zlib.compress(b"(Quokka schedule) Tj") + b"\nendstream"
    for name, data in (("ok.docx", word.getvalue()), ("ok.pdf", pdf)):
        res = people("theo").post("/api/documents", json={"name": name, "base64": base64.b64encode(data).decode(), "sizeBytes": len(data)}).json()
        assert res["status"] == "Indexed" and "Quokka schedule" in json.dumps(res)
