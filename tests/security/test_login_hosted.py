"""Sign-in limits in the hosted set-up: visitor -> website (Vercel) -> API (a second Vercel project).

Vercel replaces x-forwarded-for on every hop, so the API sees the website's address there. The website therefore passes
the visitor's address in `x-bb-visitor`, signed with PROXY_SECRET. Nothing a visitor sends can stand in for that.
"""
from __future__ import annotations

import hashlib
import hmac
import time
import uuid

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

EMAIL = "theo@acme.test"
SECRET = "test-proxy-secret-that-is-long-enough"
WEBSITE = "76.76.21.21"  # address the API sees when the website calls it


@pytest.fixture(autouse=True)
def clean_attempts(database, app):
    database("DELETE FROM login_attempts")
    yield
    database("DELETE FROM login_attempts")


@pytest.fixture()
def hosted(app, people, database, monkeypatch):
    people(None)
    database("DELETE FROM login_attempts")  # of the sign-in that prepared the demo data
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("PROXY_SECRET", SECRET)


def sign(address, secret=SECRET, at=None, path="/api/auth/login"):
    """Same as withVisitorAddress in apps/web/src/middleware.ts."""
    payload = f"{int(time.time() if at is None else at)}|{address}|{uuid.uuid4()}"
    return f"{payload}|{hmac.new(secret.encode(), f'POST {path}|{payload}'.encode(), hashlib.sha256).hexdigest()}"


def login(app, email=EMAIL, password="wrong-password", client=None, **headers):
    http = client or TestClient(app, client=("10.0.0.1", 5000), base_url="https://testserver")
    return http.post("/api/auth/login", json={"email": email, "password": password}, headers={k.replace("_", "-"): v for k, v in headers.items()})


def via_website(app, visitor, email=EMAIL, password="wrong-password", client=None, **extra):
    return login(app, email, password, client, x_forwarded_for=WEBSITE, x_bb_visitor=sign(visitor), **extra)


def test_one_visitor_trying_many_accounts_is_paused(app, hosted):
    codes = [via_website(app, "203.0.113.9", f"person{n}@acme.test").status_code for n in range(60)]
    assert codes[:50] == [401] * 50 and set(codes[50:]) == {429}
    assert via_website(app, "198.51.100.7", password=PASSWORD).status_code == 200  # other visitors are not affected


def attempts_stored(database):
    return database("SELECT count(*) FROM login_attempts")[0][0]


def test_direct_calls_to_the_hosted_api_are_refused(app, hosted, database):
    """Even with the right password, and without counting against anybody."""
    for n in range(8):
        res = login(app, password=PASSWORD, x_forwarded_for=f"203.0.113.{n}")
        assert res.status_code == 403 and "set-cookie" not in res.headers
    assert attempts_stored(database) == 0


def test_attack_through_the_website_does_not_lock_the_owner_out(app, hosted):
    """The same case that would pause every new browser if all visitors shared the website's address."""
    assert [via_website(app, "203.0.113.9").status_code for _ in range(6)] == [401] * 5 + [429]
    assert via_website(app, "198.51.100.7", password=PASSWORD).status_code == 200


def test_distributed_attack_through_the_website(app, hosted):
    codes = [[via_website(app, f"203.0.113.{n}").status_code for _ in range(4)] for n in range(30)]
    assert codes[-1] == [401, 401, 429, 429]
    assert via_website(app, "198.51.100.7").status_code == 401  # one typing mistake
    assert via_website(app, "198.51.100.7", password=PASSWORD).status_code == 200


@pytest.mark.parametrize("fake", [
    "203.0.113.{n}", "{now}|203.0.113.{n}|" + "0" * 64, "{now}|203.0.113.{n}|", "||", "a|b|c", "{now}|203.0.113.{n}|é",
])
def test_visitors_cannot_choose_their_own_address(app, hosted, database, fake):
    """A forged header is refused, whatever else is sent with it."""
    codes = []
    for n in range(8):
        value = fake.replace("{now}", str(int(time.time()))).replace("{n}", str(n)).encode("latin-1")
        client = TestClient(app, client=("10.0.0.1", 5000), base_url="https://testserver")
        res = client.post("/api/auth/login", json={"email": EMAIL, "password": "wrong-password"},
                          headers=[(b"x-forwarded-for", b"192.0.2.50"), (b"x-bb-visitor", value), (b"x-real-ip", f"198.51.100.{n}".encode())])
        codes.append(res.status_code)
    assert codes == [403] * 8 and attempts_stored(database) == 0


def test_a_different_secret_in_the_website_is_noticed_at_once(app, hosted, database, caplog, monkeypatch):
    """Nobody can sign in, instead of everybody quietly sharing one address. The log says why, without the values."""
    from app import visitor_address

    monkeypatch.setattr(visitor_address, "_hint_given", False)
    other = "another-secret-that-is-long-enough-too"
    res = login(app, password=PASSWORD, x_forwarded_for=WEBSITE, x_bb_visitor=sign("203.0.113.9", other))
    assert res.status_code == 403 and attempts_stored(database) == 0
    assert "PROXY_SECRET is missing there or differs" in caplog.text
    assert SECRET not in caplog.text and other not in caplog.text and SECRET not in res.text


def test_expired_signatures_count_under_the_address_that_sent_them(app, hosted):
    old = [login(app, x_forwarded_for="192.0.2.51", x_bb_visitor=sign(f"203.0.113.{n}", at=time.time() - 3600)).status_code for n in range(8)]
    assert old == [401] * 5 + [429] * 3
    assert via_website(app, "203.0.113.1", password=PASSWORD).status_code == 200


PLACES = [{"VERCEL": "1"}, {"NODE_ENV": "production"}, {"DATABASE_URL": "postgresql://u:p@db.hosted.example/db"}]


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("secret", [None, "", "x" * 31, " " * 40])
def test_production_does_not_start_without_a_long_proxy_secret(app, monkeypatch, place, secret):
    from app import db, security

    for key, value in place.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("PROXY_SECRET", secret) if secret is not None else monkeypatch.delenv("PROXY_SECRET", raising=False)
    monkeypatch.setattr(db, "_ready", False)
    monkeypatch.setattr(db, "connect", lambda: pytest.fail("connected"))
    with pytest.raises(security.ConfigurationError, match="PROXY_SECRET is (not set|too short)") as e:
        db.ensure_ready()
    assert not (secret or "").strip() or secret not in str(e.value)
    monkeypatch.setenv("PROXY_SECRET", SECRET)
    security.require_production_settings()


def test_running_servers_refuse_sign_ins_if_the_secret_disappears(app, hosted, monkeypatch, caplog):
    """For hosts that do not run start-up events. Other pages keep working."""
    monkeypatch.delenv("PROXY_SECRET")
    res = login(app, password=PASSWORD, x_forwarded_for=WEBSITE)
    assert res.status_code == 503 and "PROXY_SECRET" not in res.text
    assert "PROXY_SECRET is not set" in caplog.text


def test_local_development_needs_no_proxy_secret(app, people, monkeypatch):
    for key in ("VERCEL", "NODE_ENV", "PROXY_SECRET"):
        monkeypatch.delenv(key, raising=False)
    assert login(app, password=PASSWORD).status_code == 200


def test_each_visitor_of_the_website_has_an_identity_of_their_own(app, hosted, database):
    from app import login_guard

    for n in range(1, 6):
        assert via_website(app, f"203.0.113.{n}", f"v{n}@acme.test").status_code == 401
    keys = {login_guard._key("address", f"203.0.113.{n}") for n in range(1, 6)}
    assert len(keys) == 5 and {r[0] for r in database("SELECT key FROM login_attempts WHERE attempts = 1")} >= keys
    assert not database("SELECT 1 FROM login_attempts WHERE key = %s", (login_guard._key("address", WEBSITE),))


def test_forwarding_headers_are_ignored_outside_vercel(app, people, monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("PROXY_SECRET", raising=False)
    codes = [login(app, x_forwarded_for=f"203.0.113.{n}", x_bb_visitor=sign(f"203.0.113.{n}")).status_code for n in range(7)]
    assert codes == [401] * 5 + [429] * 2


def test_stored_keys_cannot_be_recomputed_without_the_server_secret(app, people, database, monkeypatch):
    """Emails and addresses are easy to guess, so a plain hash of them could be reversed from a leaked database."""
    from app import login_guard

    database("DELETE FROM login_attempts")
    login(app)
    keys = {r[0] for r in database("SELECT key FROM login_attempts")}
    assert len(keys) == 3
    guesses = set()
    for parts in (("address", EMAIL, "10.0.0.1"), ("account", EMAIL), ("address", "10.0.0.1"), ("pair", EMAIL, "10.0.0.1")):
        for sep in ("|", ":", ""):
            guesses.add(hashlib.sha256(sep.join(parts).encode()).hexdigest())
    assert not keys & guesses

    same = login_guard._key("account", EMAIL)
    assert same in keys and same == login_guard._key("account", EMAIL)  # stable across processes and restarts
    monkeypatch.setenv("AUTH_SECRET", "a-different-secret")
    assert login_guard._key("account", EMAIL) != same
