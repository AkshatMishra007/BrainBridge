"""An account exists only after its email address is confirmed, and signing up reveals nothing about existing accounts."""
from __future__ import annotations

import json
import logging
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from test_login_hosted import hosted, sign  # noqa: F401  (fixture)
from test_login_throttling import browser, clean_attempts  # noqa: F401  (fixtures)

NEW, TAKEN, OWN = "new@mail.test", "theo@acme.test", "my-own-password"


@pytest.fixture(autouse=True)
def tidy(database, clean_attempts):  # noqa: F811
    database("DELETE FROM pending_signups")
    yield
    database("DELETE FROM organizations WHERE name = 'Mail Test'")


@pytest.fixture()
def visit(browser):  # noqa: F811
    return browser("198.51.100.7")


def signup(client, email=NEW, password=OWN, **changes):
    return client.post("/api/auth/signup", json={"name": "New Person", "email": email, "password": password, "organization": "Mail Test", **changes})


def verify(client, token, password=OWN, **more):
    return client.post("/api/auth/verify", json={"token": token, "password": password, **more})


def resend(client, **body):
    return client.post("/api/auth/resend", json=body)


def login(client, email=NEW, password=OWN):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def accounts(database, email=NEW):
    return database("SELECT count(*) FROM users WHERE email = %s", (email,))[0][0]


# ------------------------------------------------------------------ the normal way


def test_sign_up_confirm_and_use(visit, browser, mail, database):  # noqa: F811
    assert signup(visit, "New@Mail.test").status_code == 202
    assert accounts(database) == 0 and database("SELECT count(*) FROM organizations WHERE name = 'Mail Test'") == [(0,)]
    done = verify(visit, mail.token(NEW))
    assert done.status_code == 201 and done.json()["user"]["role"] == "Admin" and done.json()["org"]["name"] == "Mail Test"
    assert visit.get("/api/session").json()["user"]["email"] == NEW
    assert visit.get("/api/knowledge").json() == [] and len(visit.get("/api/users").json()) == 1  # a workspace of its own
    assert login(browser("198.51.100.8")).status_code == 200
    assert database("SELECT count(*) FROM pending_signups") == [(0,)]


def test_nothing_is_open_before_the_address_is_confirmed(visit, mail):
    res = signup(visit)
    assert "set-cookie" not in res.headers and not visit.cookies
    for path in ("/api/session", "/api/knowledge", "/api/documents", "/api/users", "/api/org", "/api/dashboard/summary", "/api/activity"):
        assert visit.get(path).status_code == 401
    assert (login(visit).status_code, login(visit).json()) == (401, login(visit, "nobody@mail.test").json())  # like an unknown address


def test_accounts_from_before_need_no_confirmation(people):
    for name in ("priya", "theo", "samira", "gwen"):
        assert people(name).get("/api/session").status_code == 200


# ------------------------------------------------------------------ the link


def test_a_link_works_once(visit, browser, mail):  # noqa: F811
    signup(visit)
    token = mail.token(NEW)
    assert verify(visit, token).status_code == 201
    for client in (visit, browser("203.0.113.9")):
        again = verify(client, token)
        assert again.status_code == 400 and "set-cookie" not in again.headers


def test_a_link_used_twice_at_the_same_moment_creates_one_account(browser, mail, database):  # noqa: F811
    signup(browser("198.51.100.7"))
    token = mail.token(NEW)
    with ThreadPoolExecutor(5) as pool:
        codes = list(pool.map(lambda n: verify(browser(f"198.51.100.{n}"), token).status_code, range(5)))
    assert sorted(codes) == [201] + [400] * 4 and accounts(database) == 1


def test_two_registrations_of_one_address_confirmed_together(browser, mail, database):  # noqa: F811
    tokens = []
    for n in range(4):
        signup(browser(f"198.51.100.{n}"))
        tokens.append(mail.token(NEW))
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda t: verify(browser("198.51.100.7"), t).status_code, tokens))
    assert sorted(codes) == [201] + [400] * 3 and accounts(database) == 1
    assert database("SELECT count(*) FROM organizations WHERE name = 'Mail Test'") == [(1,)]


def test_an_expired_link_can_be_exchanged_for_a_new_one(visit, mail, database):
    signup(visit)
    old = mail.token(NEW)
    database("UPDATE pending_signups SET expires_at = now() - interval '1 second'")
    assert verify(visit, old).status_code == 400 and accounts(database) == 0
    assert resend(visit, token=old).status_code == 202
    new = mail.token(NEW)
    assert new != old and verify(visit, old).status_code == 400
    assert verify(visit, new).status_code == 201


def test_sending_again_replaces_the_link_and_keeps_the_address(visit, mail, database):
    registration = signup(visit).json()["registration"]
    first = mail.token(NEW)
    res = resend(visit, registration=registration, email="attacker@mail.test")
    assert res.status_code == 202 and not mail.to("attacker@mail.test") and len(mail.to(NEW)) == 2
    assert verify(visit, first).status_code == 400
    assert verify(visit, mail.token(NEW), email="attacker@mail.test").json()["user"]["email"] == NEW
    assert accounts(database, "attacker@mail.test") == 0
    assert resend(visit, registration=registration).status_code == 202 and len(mail.to(NEW)) == 2  # finished: nothing more to send


def test_made_up_links_and_registrations(visit, mail, database):
    signup(visit)
    for token in ("", "x", "x" * 43, mail.token(NEW)[:-1], mail.token(NEW) + "x", None, 5, ["a"]):
        assert verify(visit, token).status_code == 400
    stored = database("SELECT token_hash, id FROM pending_signups")[0]
    assert all(verify(visit, value).status_code == 400 for value in stored)  # what is in the database is of no use
    assert resend(visit, registration="made-up").json().keys() == signup(visit).json().keys()


def test_the_password_is_needed_too_and_cannot_be_guessed(visit, mail, database):
    signup(visit)
    token = mail.token(NEW)
    assert [verify(visit, token, f"guess-{n}").status_code for n in range(7)] == [401] * 5 + [429] * 2
    assert verify(visit, token).status_code == 429 and accounts(database) == 0
    database("UPDATE login_attempts SET locked_until = now() - interval '1 second' WHERE locked_until IS NOT NULL")
    assert verify(visit, token).status_code == 201  # the pause ends by itself


def test_registering_somebody_elses_address_gives_the_attacker_nothing(browser, mail, database):  # noqa: F811
    """The attacker waits for the owner of the mailbox to click. The click alone, or with the owner's password, does nothing."""
    attacker, owner = browser("203.0.113.9"), browser("198.51.100.7")
    signup(attacker, password="attackers-password")
    planted = mail.token(NEW)
    assert verify(owner, planted, OWN).status_code == 401 and accounts(database) == 0
    signup(owner)
    assert verify(owner, mail.token(NEW)).status_code == 201
    assert verify(attacker, planted, "attackers-password").status_code == 400
    assert login(attacker, password="attackers-password").status_code == 401 and login(owner).status_code == 200


def test_an_address_that_gets_an_account_meanwhile(visit, people, mail, database):
    signup(visit)
    people("priya").post("/api/users", json={"name": "Some One", "email": NEW, "password": "set-by-the-admin"})
    assert verify(visit, mail.token(NEW)).status_code == 409  # the mailbox and the password are proven, so this may be said
    assert database("SELECT count(*) FROM organizations WHERE name = 'Mail Test'") == [(0,)]
    database("DELETE FROM users WHERE email = %s", (NEW,))


def test_old_registrations_are_deleted(visit, mail, database):
    database("""INSERT INTO pending_signups (id, email, name, organization_name, password_hash, expires_at)
                SELECT 'old' || n, 'old@mail.test', 'x', 'x', 'x', now() - interval '8 days' FROM generate_series(1, 150) n""")
    signup(visit)
    signup(visit, "second@mail.test")
    assert database("SELECT count(*) FROM pending_signups WHERE id LIKE 'old%%'") == [(0,)]
    assert database("SELECT count(*) FROM pending_signups") == [(2,)]


# ------------------------------------------------------------------ secrets stay secret


def test_token_password_and_address_do_not_leak(visit, mail, database, caplog):
    caplog.set_level(logging.DEBUG)
    res = signup(visit)
    token = mail.token(NEW)
    assert len(token) >= 43  # 256 random bits
    stored = json.dumps(database("SELECT row_to_json(p) FROM pending_signups p"))
    assert token not in stored and OWN not in stored
    assert set(res.json()) == {"registration", "message"} and token not in res.text and NEW not in res.text
    verify(visit, token, "wrong")
    verify(visit, token)
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name == "brainbridge")
    assert not any(x in logged for x in (token, OWN, NEW, "New Person"))


def test_the_email_contains_nothing_typed_by_the_visitor(visit, mail):
    """Otherwise a stranger could use the form to send their own message or link to anybody."""
    signup(visit, name="Win money http://evil.test", organization="http://evil.test")
    assert "evil" not in mail.to(NEW)[-1]


@pytest.mark.parametrize("address", ["a,b@mail.test", "a@mail.test,b@mail.test", "<a@mail.test>", 'a"b@mail.test', "a;b@mail.test", "ü@mail.test",
                                     "a@mail.test\nBcc: b@mail.test", "a" * 250 + "@mail.test"])
def test_addresses_that_could_reach_somebody_else_are_refused(visit, address, mail, database):
    assert signup(visit, address).status_code == 422
    assert database("SELECT count(*) FROM pending_signups") == [(0,)] and not list(mail.folder.iterdir())


# ------------------------------------------------------------------ existing accounts are not revealed


def test_taken_and_free_addresses_get_the_same_answer(browser, mail, database):  # noqa: F811
    free, taken = browser("198.51.100.7"), browser("198.51.100.8")
    before = database("SELECT row_to_json(u) FROM users u WHERE email = %s", (TAKEN,))
    for step in range(7):
        a, b = signup(free), signup(taken, TAKEN)
        assert a.status_code == b.status_code and set(a.headers) == set(b.headers)
        assert {k: v for k, v in a.json().items() if k != "registration"} == {k: v for k, v in b.json().items() if k != "registration"}
        if step < 5:
            assert len(a.json()["registration"]) == len(b.json()["registration"])
    assert a.status_code == 429
    assert len(mail.to(NEW)) == len(mail.to(TAKEN)) == 5  # the owner of the mailbox is told, nobody else
    assert "already have an account" in mail.to(TAKEN)[-1] and "token" not in mail.to(TAKEN)[-1]
    assert database("SELECT row_to_json(u) FROM users u WHERE email = %s", (TAKEN,)) == before
    for bad in ({"name": "x"}, {"password": "short"}, {"organization": ""}):
        assert signup(free, **bad).text == signup(free, TAKEN, **bad).text


def test_sending_again_does_not_reveal_it_either(browser, mail):  # noqa: F811
    a, b = browser("198.51.100.7"), browser("198.51.100.8")
    ra, rb = signup(a).json()["registration"], signup(b, TAKEN).json()["registration"]
    for _ in range(6):
        x, y = resend(a, registration=ra), resend(b, registration=rb)
        assert x.status_code == y.status_code and x.json().get("message") == y.json().get("message") and x.json().get("error") == y.json().get("error")
    assert x.status_code == 429 and len(mail.to(NEW)) == len(mail.to(TAKEN)) == 5


def test_both_cases_do_the_same_work(browser, mail, monkeypatch):  # noqa: F811
    """The response time must not reveal it: same number of password hashes, database statements and emails."""
    from app.routers import signup as module

    done: list[str] = []
    execute, hashed = psycopg.Connection.execute, module.hash_password
    monkeypatch.setattr(psycopg.Connection, "execute", lambda self, sql, *a, **k: (done.append(" ".join(str(sql).split())[:40]), execute(self, sql, *a, **k))[1])
    monkeypatch.setattr(module, "hash_password", lambda p: (done.append("hash"), hashed(p))[1])
    traces = []
    for address, email in (("198.51.100.7", NEW), ("198.51.100.8", TAKEN)):
        done.clear()
        assert signup(browser(address), email).status_code == 202
        traces.append(list(done))
    assert traces[0] == traces[1] and traces[0].count("hash") == 1


def test_response_times_are_alike(browser, mail, database):  # noqa: F811
    def measure(email, n):
        database("DELETE FROM login_attempts")
        client, start = browser(f"198.51.100.{n}"), time.perf_counter()
        signup(client, email)
        return time.perf_counter() - start

    times = {email: [] for email in (NEW, TAKEN)}
    for n in range(24):
        for email in times:
            times[email].append(measure(email, n))
    free, taken = (statistics.median(t) for t in times.values())
    assert 0.6 < free / taken < 1.6, (free, taken)


def test_admins_cannot_test_many_addresses(people, database):
    """Adding a person has to say that an address is taken, but not without limit."""
    def add(who, email):
        return people(who).post("/api/users", json={"name": "Some One", "email": email, "password": "longenough1"}).status_code

    assert [add("priya", TAKEN) for _ in range(12)] == [409] * 11 + [429]
    assert add("priya", "free@mail.test") == 429  # looks the same while paused
    assert add("gwen", "other@mail.test") == 201  # other workspaces are not affected
    database("UPDATE login_attempts SET locked_until = now() - interval '1 second' WHERE locked_until IS NOT NULL")
    assert add("priya", "free@mail.test") == 201
    database("DELETE FROM users WHERE email IN ('free@mail.test', 'other@mail.test')")


# ------------------------------------------------------------------ sending email in production


def website(app, email=NEW, path="signup", address="203.0.113.7", **changes):
    http = TestClient(app, base_url="https://testserver", headers={"x-forwarded-for": "76.76.21.21", "x-bb-visitor": sign(address, path=f"/api/auth/{path}")})
    return signup(http, email, **changes) if path == "signup" else resend(http, **changes)


def test_production_sends_the_link_by_smtp(app, hosted, smtp, visit):  # noqa: F811
    http = TestClient(app, base_url="https://evil.test", headers={"host": "evil.test", "x-forwarded-host": "evil.test", "x-bb-visitor": sign("203.0.113.7", path="/api/auth/signup")})
    assert signup(http).status_code == 202
    text = smtp.mail.to(NEW)[-1]
    assert "https://bb.example/verify#token=" in text and "evil" not in text  # never built from the request
    assert "From: BrainBridge <no-reply@bb.example>" in text and "AUTH" not in smtp.commands
    done = verify(TestClient(app, base_url="https://testserver"), smtp.mail.token(NEW))
    assert done.status_code == 201 and "secure" in done.headers["set-cookie"].lower()


def test_smtp_sign_in_is_used_when_configured(app, smtp, monkeypatch):
    import base64

    from app.mailer import mailer

    monkeypatch.setenv("SMTP_USERNAME", "user")
    monkeypatch.setenv("SMTP_PASSWORD", "pass")
    mailer().send(NEW, "Subject", "Text")
    assert base64.b64decode(smtp.logins[0].split()[-1]) == b"\0user\0pass" and len(smtp.mail.to(NEW)) == 1


@pytest.mark.parametrize("missing", ["SMTP_HOST", "MAIL_FROM", "APP_URL"])
def test_without_email_settings_production_closes_sign_up_only(app, hosted, smtp, mail, monkeypatch, caplog, database, missing):  # noqa: F811
    monkeypatch.delenv(missing)
    for email in (NEW, TAKEN):
        res = website(app, email)
        assert res.status_code == 503 and missing not in res.text and "token" not in res.text
    assert missing in caplog.text
    assert database("SELECT count(*) FROM pending_signups") == [(0,)] and accounts(database) == 0
    assert not list(mail.folder.glob("*.txt")) and not smtp.mail.to(NEW)  # and nothing is saved as a file instead
    http = TestClient(app, base_url="https://testserver", headers={"x-bb-visitor": sign("203.0.113.7")})
    assert login(http, TAKEN, PASSWORD).status_code == 200


LOCAL_ADDRESSES = ["http://localhost:3000", "http://localhost", "http://127.0.0.1:3000", "http://[::1]:3000"]
NOT_ADDRESSES = ["ftp://bb.example", "javascript:alert(1)", "bb.example", "//bb.example", "https://", "http://", "https://[", "https://bb.example?x=1", "https://bb.example#x"]


@pytest.mark.parametrize("place", [{"VERCEL": "1"}, {"NODE_ENV": "production"}, {"DATABASE_URL": "postgresql://u:p@db.hosted.example/db"}])
@pytest.mark.parametrize("url", ["", "http://bb.example", "https://localhost", "https://127.0.0.1", "https://app.localhost", "http://localhost.evil.test",
                                 *LOCAL_ADDRESSES, *NOT_ADDRESSES])
def test_production_accepts_only_a_public_https_address(app, smtp, monkeypatch, place, url):
    """There is no exception for tests: they read the link from the email and never open it."""
    from app import mailer

    for key, value in place.items():
        monkeypatch.setenv(key, value)
    assert mailer.problem() is None  # https://bb.example, set by the fixture
    monkeypatch.setenv("APP_URL", url)
    assert "APP_URL" in mailer.problem() and mailer.mailer() is None


NOT_PUBLIC = [
    "10.0.0.5", "10.255.255.254", "172.16.0.1", "172.31.255.1", "192.168.0.20", "192.168.1.10:8443",  # private networks
    "127.0.0.1", "127.8.8.8", "169.254.1.1", "169.254.169.254", "0.0.0.0", "100.64.0.1", "224.0.0.1", "255.255.255.255",
    "[::1]", "[::]", "[fc00::1]", "[fd12:3456::1]", "[fe80::1]", "[::ffff:192.168.1.10]", "[::ffff:127.0.0.1]",
    "2130706433", "127.1", "0x7f.0.0.1", "0x7f000001", "192.168.1",  # other spellings of such addresses
    "brainbridge.internal", "BrainBridge.Internal", "brainbridge.internal.", "nas.local", "app.localhost", "wiki.corp", "app.lan", "app.home.arpa", "host.localdomain",
    "brainbridge", "localhost", "web-1", "a..com", ".com", "-a.com", "a b.com",
]
PUBLIC = [
    "brainbridge-example.vercel.app", "brainbridge-git-main-demo.vercel.app", "my-preview-5678.vercel.app", "brainbridge.com", "www.brainbridge.co.in",
    "app.brainbridge.io:8443", "BrainBridge.App", "internal.brainbridge.com", "local.brainbridge.com", "10.brainbridge.com", "xn--mnchen-3ya.de", "8.8.8.8",
    "172.32.0.1", "[2606:4700:4700::1111]", "brainbridge.com/app",
]


@pytest.fixture()
def no_dns(monkeypatch):
    """Judging an address must not depend on the network."""
    import socket

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
        monkeypatch.setattr(socket, name, lambda *a, **k: pytest.fail("asked DNS"))


@pytest.mark.parametrize("host", NOT_PUBLIC)
def test_production_refuses_private_and_internal_addresses(app, smtp, monkeypatch, no_dns, host):
    from app import mailer

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("APP_URL", f"https://{host}")
    assert mailer.problem().startswith("APP_URL is not a public address") and mailer.mailer() is None
    assert host not in mailer.problem()


@pytest.mark.parametrize("host", PUBLIC)
def test_production_accepts_public_addresses(app, smtp, monkeypatch, no_dns, host):
    from app import mailer

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("APP_URL", f"https://{host}")
    assert mailer.problem() is None and mailer.mailer() is not None


@pytest.mark.parametrize("url", ["http://localhost:3000", "http://127.0.0.1:3000", "http://bb.example", "ftp://bb.example", "https://192.168.1.10", "https://brainbridge.internal"])
def test_a_wrong_address_closes_sign_up_in_production_and_the_log_says_why(app, hosted, smtp, monkeypatch, caplog, database, url):  # noqa: F811
    monkeypatch.setenv("APP_URL", url)
    a, b = website(app, NEW), website(app, TAKEN, address="203.0.113.8")
    assert (a.status_code, a.text) == (b.status_code, b.text) and a.status_code == 503 and "APP_URL" not in a.text
    assert "Sign-up is closed because email cannot be sent: APP_URL" in caplog.text
    assert "DATA" not in smtp.commands and database("SELECT count(*) FROM pending_signups") == [(0,)]


@pytest.mark.parametrize("url", [None, *LOCAL_ADDRESSES, "https://bb.example/", "http://192.168.1.10:3000", "http://my-laptop.local:3000"])
def test_local_development_may_use_its_own_address(visit, mail, monkeypatch, url):
    monkeypatch.setenv("APP_URL", url) if url else monkeypatch.delenv("APP_URL", raising=False)
    assert signup(visit).status_code == 202
    assert f"\n{(url or 'http://localhost:3000').rstrip('/')}/verify#token=" in mail.to(NEW)[-1]
    assert verify(visit, mail.token(NEW)).status_code == 201


@pytest.mark.parametrize("url", NOT_ADDRESSES)
def test_local_development_notices_a_wrong_address_too(visit, mail, monkeypatch, url):
    monkeypatch.setenv("APP_URL", url)
    assert signup(visit).status_code == 503 and not mail.to(NEW)


def test_nothing_is_sent_over_an_unencrypted_connection(app, hosted, smtp, monkeypatch):  # noqa: F811
    """The server offers no encryption. That is accepted only on the same machine."""
    from app import mailer

    monkeypatch.setattr(mailer, "_LOCAL_HOSTS", ())
    monkeypatch.setenv("SMTP_USERNAME", "user")
    monkeypatch.setenv("SMTP_PASSWORD", "pass")
    assert website(app).status_code == 503
    assert not {"AUTH", "MAIL", "DATA"} & set(smtp.commands)


def test_a_failed_email_looks_the_same_for_every_address_and_can_be_repeated(app, hosted, smtp, caplog, database):  # noqa: F811
    smtp.refuse = True
    a, b = website(app, NEW), website(app, TAKEN, address="203.0.113.8")
    assert (a.status_code, a.text) == (b.status_code, b.text) and a.status_code == 503
    assert "SMTPRecipientsRefused" in caplog.text and NEW not in caplog.text and TAKEN not in caplog.text
    smtp.refuse = False
    assert website(app, NEW).status_code == 202 and len(smtp.mail.to(NEW)) == 1


def test_a_mail_server_that_does_not_answer(app, hosted, smtp, monkeypatch, caplog):  # noqa: F811
    smtp.close()
    assert website(app).status_code == 503 and "ConnectionRefusedError" in caplog.text


# ------------------------------------------------------------------ cookies and other sites


@pytest.mark.parametrize("place", [{"VERCEL": "1"}, {"NODE_ENV": "production"}])
def test_cookies_are_protected_in_production(app, people, monkeypatch, place):
    people(None)
    for key, value in {**place, "PROXY_SECRET": "test-proxy-secret-that-is-long-enough"}.items():
        monkeypatch.setenv(key, value)
    http = TestClient(app, base_url="https://testserver", headers={"x-bb-visitor": sign("203.0.113.7")})
    res = login(http, TAKEN, PASSWORD)
    cookies = res.headers.get_list("set-cookie") + http.post("/api/auth/logout").headers.get_list("set-cookie")
    assert len(cookies) == 3
    for cookie in map(str.lower, cookies):
        assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie and "domain=" not in cookie


def test_other_websites_cannot_read_answers_or_send_forms(people):
    theo = people("theo")
    headers = {"origin": "https://evil.test"}
    for res in (theo.get("/api/session", headers=headers), theo.options("/api/session", headers={**headers, "access-control-request-method": "POST"})):
        assert not [h for h in res.headers if h.startswith("access-control-")]
    form = theo.post("/api/documents", content=b'{"name": "a.txt", "text": "x"}', headers={**headers, "content-type": "text/plain"})
    assert form.status_code == 400
