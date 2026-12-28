"""Guessing is slowed down without giving an attacker a way to lock the real owner out."""
from __future__ import annotations

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

EMAIL = "theo@acme.test"
OWNER = "198.51.100.7"


@pytest.fixture(autouse=True)
def clean_attempts(database, app):
    database("DELETE FROM login_attempts")
    yield
    database("DELETE FROM login_attempts")


@pytest.fixture()
def browser(app, people):
    """A browser with its own cookies at a network address."""
    return lambda address: TestClient(app, client=(address, 5000))


def attempt(client, email=EMAIL, password="wrong-password"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def distributed_attack(browser, addresses=60, each=6, email=EMAIL):
    return [[attempt(b, email).status_code for _ in range(each)] for b in (browser(f"203.0.113.{n}") for n in range(addresses))]


def test_owner_can_sign_in_from_a_new_browser_during_a_distributed_attack(browser):
    distributed_attack(browser)
    assert attempt(browser(OWNER), password=PASSWORD).status_code == 200


def test_owner_may_mistype_once_during_a_distributed_attack(browser):
    distributed_attack(browser)
    owner = browser(OWNER)
    assert attempt(owner).status_code == 401
    assert attempt(owner, password=PASSWORD).status_code == 200


def test_distributed_attack_gets_fewer_guesses_per_address(browser):
    """Every address first gets 5 guesses. Once the account is clearly under attack, new addresses get only 2."""
    codes = distributed_attack(browser)
    assert codes[0].count(401) == 5
    assert all(c == [401, 401, 429, 429, 429, 429] for c in codes[-40:])


def test_owners_usual_browser_works_even_from_the_attackers_address(browser):
    """Same office or college network as the attacker: the address is paused, the known browser is not."""
    usual = browser("203.0.113.9")
    assert attempt(usual, password=PASSWORD).status_code == 200
    usual.post("/api/auth/logout")
    attacker = browser("203.0.113.9")
    for _ in range(10):
        attempt(attacker)
    assert attempt(attacker, password=PASSWORD).status_code == 429
    assert attempt(usual, password=PASSWORD).status_code == 200


def test_a_known_browser_is_limited_too(browser, database):
    """A stolen browser cookie gives no free guesses, and the pause ends by itself."""
    usual = browser(OWNER)
    attempt(usual, password=PASSWORD)
    assert [attempt(usual).status_code for _ in range(6)] == [401] * 5 + [429]
    database("UPDATE login_attempts SET locked_until = now() - interval '1 second' WHERE locked_until IS NOT NULL")
    assert attempt(usual, password=PASSWORD).status_code == 200


def test_a_known_browser_counts_only_for_its_own_account(browser):
    own = browser("203.0.113.9")
    attempt(own, "dana@acme.test", PASSWORD)
    assert [attempt(own, EMAIL).status_code for _ in range(6)] == [401] * 5 + [429]
    victim_elsewhere = browser(OWNER)
    assert attempt(victim_elsewhere, password=PASSWORD).status_code == 200


def test_forged_or_changed_browser_cookies_are_ignored(browser):
    genuine = browser(OWNER)
    assert "bb_device" in attempt(genuine, password=PASSWORD).headers["set-cookie"]
    value = next(c.value for c in genuine.cookies.jar if c.name == "bb_device")
    for bad in ("x", "1.2.3", value[:-2] + "zz", value + "é", ""):
        attacker = browser("203.0.113.50")
        res = attacker.post(
            "/api/auth/login", json={"email": EMAIL, "password": "wrong-password"},
            headers=[(b"cookie", f"bb_device={bad}".encode("latin-1"))],
        )
        assert res.status_code in (401, 429)
    assert attempt(browser("203.0.113.50"), password=PASSWORD).status_code == 429  # all counted against the address


def test_browser_cookie_cannot_sign_anyone_in_and_reveals_nothing(browser):
    b = browser(OWNER)
    header = attempt(b, password=PASSWORD).headers["set-cookie"].lower()
    device = header[header.index("bb_device"):]
    assert "httponly" in device and "samesite=lax" in device and "path=/api/auth" in device
    value = next(c.value for c in b.cookies.jar if c.name == "bb_device")
    assert "theo" not in value and "u-theo" not in value
    other = browser(OWNER)
    other.cookies.set("bb_session", value)
    assert other.get("/api/session").status_code == 401


def test_one_address_trying_many_accounts_is_paused(browser):
    """IP-level limit: one guess each at many accounts never reaches the per-account limit."""
    attacker = browser("203.0.113.9")
    codes = [attempt(attacker, f"person{n}@acme.test").status_code for n in range(60)]
    assert codes[:50] == [401] * 50 and set(codes[50:]) == {429}
    assert attempt(browser(OWNER), password=PASSWORD).status_code == 200


def test_ordinary_sign_ins_do_not_use_up_the_address_limit(browser):
    for _ in range(60):
        assert attempt(browser("192.0.2.10"), password=PASSWORD).status_code == 200


def test_ipv6_addresses_of_one_network_count_together(browser):
    codes = [attempt(browser(f"2001:db8:1:2::{n:x}")).status_code for n in range(1, 8)]
    assert codes == [401] * 5 + [429] * 2


def test_known_and_unknown_accounts_look_the_same_under_attack(browser):
    real = distributed_attack(browser, 30)
    fake = distributed_attack(browser, 30, email="nobody@acme.test")
    assert real == fake
    a, b = browser(OWNER), browser("198.51.100.8")
    answers = [[(r.status_code, r.json(), "set-cookie" in r.headers) for r in (attempt(c, e) for _ in range(4))] for c, e in ((a, EMAIL), (b, "nobody@acme.test"))]
    assert answers[0] == answers[1]


def test_attack_is_recorded_once_not_hundreds_of_times(browser, database):
    distributed_attack(browser)
    rows = database("SELECT action FROM audit_events WHERE action IN ('Sign-in paused', 'Unusual sign-in attempts')")
    assert 1 <= len(rows) <= 8
    assert ("Unusual sign-in attempts",) in rows
