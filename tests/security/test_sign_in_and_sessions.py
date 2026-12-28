"""Repeated wrong passwords are slowed down, and signing out really ends the session."""
from __future__ import annotations

import time

import pytest
from conftest import PASSWORD, Client

EMAIL = "theo@acme.test"
COOKIE = "bb_session"


def attempt(client, email=EMAIL, password="wrong-password", **kwargs):
    return client.post("/api/auth/login", json={"email": email, "password": password}, **kwargs)


@pytest.fixture(autouse=True)
def clean_attempts(database, app):
    database("DELETE FROM login_attempts")
    yield
    database("DELETE FROM login_attempts")


def test_repeated_failures_are_blocked_temporarily(people):
    guest = people(None)
    assert [attempt(guest).status_code for _ in range(5)] == [401] * 5
    blocked = attempt(guest)
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 300
    # Even the right password waits, otherwise the pause would not slow guessing.
    assert attempt(guest, password=PASSWORD).status_code == 429


def test_sign_in_works_again_after_the_pause(people, database):
    guest = people(None)
    for _ in range(6):
        attempt(guest)
    database("UPDATE login_attempts SET locked_until = now() - interval '1 second' WHERE locked_until IS NOT NULL")
    assert attempt(guest, password=PASSWORD).status_code == 200


def test_waiting_attempts_do_not_extend_the_pause(people, database):
    guest = people(None)
    for _ in range(6):
        attempt(guest)
    until = database("SELECT max(locked_until) FROM login_attempts")
    for _ in range(5):
        assert attempt(guest).status_code == 429
    assert database("SELECT max(locked_until) FROM login_attempts") == until


def test_success_clears_earlier_failures(people):
    guest = people(None)
    for _ in range(3):
        assert [attempt(guest).status_code for _ in range(4)] == [401] * 4
        assert attempt(guest, password=PASSWORD).status_code == 200


def test_other_accounts_are_not_affected(people):
    guest = people(None)
    for _ in range(6):
        attempt(guest)
    assert attempt(guest, email="dana@acme.test", password=PASSWORD).status_code == 200


def test_one_attacker_does_not_lock_the_owner_out(app, people, database):
    """A pause belongs to the address that caused it, so the real user can still sign in from elsewhere."""
    from fastapi.testclient import TestClient

    attacker = TestClient(app, client=("203.0.113.9", 5000))
    for _ in range(60):
        attempt(attacker)
    assert attempt(attacker).status_code == 429
    owner = TestClient(app, client=("198.51.100.7", 5000))
    assert attempt(owner, password=PASSWORD).status_code == 200


def test_changing_address_does_not_allow_unlimited_guessing(app, people):
    """Guessing from many addresses tightens the limit for each address. It must not lock the account itself;
    see test_login_throttling.py for the owner's side."""
    from fastapi.testclient import TestClient

    guesses = 0
    for n in range(25):
        attacker = TestClient(app, client=(f"203.0.113.{n}", 5000))
        guesses += sum(attempt(attacker).status_code == 401 for _ in range(5))
    assert guesses == 4 * 5 + 21 * 2  # 5 each until 20 attempts are reached, then 2 each


def test_answers_do_not_reveal_whether_an_account_exists(people):
    guest = people(None)
    known = [attempt(guest) for _ in range(6)]
    unknown = [attempt(guest, email="nobody@acme.test") for _ in range(6)]
    assert [(r.status_code, r.json()) for r in known] == [(r.status_code, r.json()) for r in unknown]


def test_attempt_records_hold_no_addresses_emails_or_passwords(people, database):
    attempt(people(None), password="hunter2-secret")
    stored = str(database("SELECT * FROM login_attempts"))
    assert "theo" not in stored and "hunter2" not in stored and "testclient" not in stored


# ------------------------------------------------------------------ sessions


def test_copied_cookie_stops_working_after_sign_out(app, people, database):
    owner = Client(app, EMAIL)
    copied = owner.cookies[COOKIE]
    thief = people(None)
    thief.cookies.set(COOKIE, copied)
    assert thief.get("/api/session").status_code == 200

    assert owner.post("/api/auth/logout").status_code == 200
    for path in ("/api/session", "/api/knowledge", "/api/transfers"):
        assert thief.get(path).status_code == 401
    assert copied not in str(database("SELECT * FROM revoked_sessions"))

    again = Client(app, EMAIL)
    assert again.get("/api/session").status_code == 200


def test_signing_out_ends_only_that_session(app, people):
    laptop = Client(app, EMAIL)
    time.sleep(0.01)
    phone = Client(app, EMAIL)
    laptop.post("/api/auth/logout")
    assert phone.get("/api/session").status_code == 200


def test_sign_out_is_safe_to_repeat(app, people):
    owner = Client(app, EMAIL)
    copied = owner.cookies[COOKIE]
    assert owner.post("/api/auth/logout").status_code == 200
    again = people(None)
    assert again.post("/api/auth/logout").status_code == 200
    again.cookies.set(COOKIE, copied)
    assert again.post("/api/auth/logout").status_code == 200


def test_expired_and_forged_sessions_are_rejected(app, people, monkeypatch):
    from app import security

    token = security.create_session_token("u-theo")
    guest = people(None)
    guest.cookies.set(COOKIE, token)
    assert guest.get("/api/session").status_code == 200

    real = time.time
    monkeypatch.setattr(security.time, "time", lambda: real() + security.SESSION_DAYS * 86_400 + 1)
    assert guest.get("/api/session").status_code == 401
    monkeypatch.undo()

    user, expiry, signature = token.split(".")
    for bad in (f"u-priya.{expiry}.{signature}", f"{user}.{int(expiry) + 1}.{signature}", f"{user}.{expiry}.", "x"):
        forged = people(None)
        forged.cookies.set(COOKIE, bad)
        assert forged.get("/api/session").status_code == 401


def test_cookie_attributes(people):
    res = attempt(people(None), password=PASSWORD)
    header = res.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header and "path=/" in header
