"""Fixtures for the Python tests (tests/security and tests/product).

Run from the repository root (after `pip install -r apps/api/requirements-dev.txt`):

    python -m pytest tests

The tests never use DATABASE_URL. Each run creates its own database and removes it afterwards:
  * TEST_DATABASE_URL set  -> a new, randomly named database on that PostgreSQL server
                              (the user needs CREATE DATABASE and the server needs pgvector);
  * TEST_DATABASE_URL unset -> an embedded PostgreSQL (pgserver) in a temporary folder.
"""
from __future__ import annotations

import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path[:0] = [str(API_DIR), str(Path(__file__).parent / "security")]

PASSWORD = "BrainBridge@2026"  # public demo password from docs/DEMO.md
MARKER = "zanzibar-ledger-marker"  # appears only in the interview answers created by the tests


@pytest.fixture(scope="session")
def server_url():
    """URL of a PostgreSQL server on which throwaway databases may be created."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    pgserver = pytest.importorskip("pgserver", reason="Set TEST_DATABASE_URL or install pgserver.")
    with tempfile.TemporaryDirectory(prefix="bb-test-pg-", ignore_cleanup_errors=True) as folder:
        server = pgserver.get_server(folder, cleanup_mode="stop")
        yield server.get_uri()
        server.cleanup()


@pytest.fixture(scope="session")
def make_database(server_url):
    """Returns a function that creates an empty throwaway database and gives its URL."""
    created: list[str] = []

    def create() -> str:
        name = f"bb_test_{secrets.token_hex(6)}"
        with psycopg.connect(server_url, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{name}"')
        created.append(name)
        return make_conninfo(server_url, dbname=name)

    yield create
    with psycopg.connect(server_url, autocommit=True) as conn:
        for name in created:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture(scope="session")
def app(make_database):
    os.environ["DATABASE_URL"] = make_database()
    os.environ["AUTH_SECRET"] = "test-only-secret-of-more-than-32-characters"
    os.environ["MAIL_OUTBOX"] = tempfile.mkdtemp(prefix="bb-test-mail-")
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "VERCEL", "NODE_ENV", "POSTGRES_URL", "PROXY_SECRET", "APP_URL", "SMTP_HOST", "SMTP_USERNAME"):
        os.environ.pop(key, None)  # deterministic interview engine; no calls to outside services
    from app.db import ensure_ready
    from app.main import app as fastapi_app

    ensure_ready()  # create the tables now, so every test file also works on its own
    return fastapi_app


class Mail:
    """The emails that were sent, read from the files that the API (development) or smtp_stub.py wrote."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def to(self, address: str) -> list[str]:
        texts = [f.read_text(encoding="utf8") for f in sorted(self.folder.glob("*.txt"))]
        return [t for t in texts if t.startswith(f"To: {address}\n")]

    def token(self, address: str) -> str:
        return re.search(r"/verify#token=([\w-]+)", self.to(address)[-1]).group(1)


@pytest.fixture()
def mail(app, tmp_path, monkeypatch) -> Mail:
    monkeypatch.setenv("MAIL_OUTBOX", str(tmp_path))
    return Mail(tmp_path)


@pytest.fixture()
def smtp(app, tmp_path, monkeypatch):
    """A real SMTP server on this machine, configured as in production."""
    from smtp_stub import SmtpStub

    stub = SmtpStub(tmp_path / "smtp")
    for key, value in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(stub.port), "MAIL_FROM": "BrainBridge <no-reply@bb.example>",
                       "APP_URL": "https://bb.example"}.items():
        monkeypatch.setenv(key, value)
    stub.mail = Mail(stub.folder)
    yield stub
    stub.close()


@pytest.fixture(scope="session")
def database(app):
    """Direct access to the test database, for arranging state the API cannot create."""

    def run(sql: str, params=()):
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            cur = conn.execute(sql, params)
            return cur.fetchall() if cur.description else None

    return run


class Client:
    """One signed-in person."""

    def __init__(self, app, email: str | None = None, password: str = PASSWORD):
        from fastapi.testclient import TestClient

        self.http = TestClient(app, base_url="http://testserver", raise_server_exceptions=False)
        self.me = None
        if email:
            res = self.http.post("/api/auth/login", json={"email": email, "password": password})
            assert res.status_code == 200, res.text
            self.me = res.json()["user"]

    def __getattr__(self, name):  # get / post / patch / delete / cookies
        return getattr(self.http, name)


@pytest.fixture()
def people(app):
    """Fresh demo data, then a sign-in on demand: people('theo')."""
    admin = Client(app, "priya@acme.test")
    assert admin.post("/api/admin/reset").status_code == 201
    cache: dict[str, Client] = {}

    def sign_in(name: str | None) -> Client:
        if name is None:
            return Client(app)
        if name not in cache:
            company = "globex" if name in ("gwen", "omar") else "acme"
            cache[name] = Client(app, f"{name}@{company}.test")
        return cache[name]

    return sign_in


@pytest.fixture()
def interview(people):
    """An interview finished by Theo (Employee). Its knowledge item is waiting for review."""
    theo = people("theo")
    i = theo.post("/api/interviews", json={"area": "Payments platform", "topic": "Ledger key rotation"}).json()
    for _ in range(3):
        theo.post(
            f"/api/interviews/{i['id']}/answer",
            json={"answer": f"First I open the vault console, then I run the {MARKER} script, and if it fails I call the on-call lead."},
        )
    done = theo.post(f"/api/interviews/{i['id']}/complete").json()
    return {"id": i["id"], "knowledge_id": done["knowledge"]["id"]}
