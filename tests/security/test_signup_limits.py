"""Creating workspaces automatically is slowed down, without a way for an attacker to keep others from signing up."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_login_hosted import hosted, sign  # noqa: F401  (fixture)
from test_login_throttling import attempt, browser, clean_attempts  # noqa: F401  (fixtures)

HOME, BOT = "198.51.100.7", "203.0.113.9"


@pytest.fixture(autouse=True)
def tidy(database, clean_attempts, mail):  # noqa: F811
    database("DELETE FROM pending_signups")
    yield
    database("DELETE FROM organizations WHERE name = 'Signup Test'")


def signup(client, email, **changes):
    body = {"name": "New Person", "email": email, "password": "longenough1", "organization": "Signup Test", **changes}
    return client.post("/api/auth/signup", json=body)


def registrations(database):
    return database("SELECT count(*) FROM pending_signups")[0][0]


def expire(database, minutes):
    """Lets time pass for every counter."""
    database("UPDATE login_attempts SET window_start = window_start - make_interval(mins => %s), locked_until = locked_until - make_interval(mins => %s)", (minutes, minutes))


def test_a_class_behind_one_address_can_sign_up(browser):  # noqa: F811
    assert [signup(browser(HOME), f"student{n}@signup.test").status_code for n in range(20)] == [202] * 20


def test_one_address_cannot_create_workspaces_without_end(browser, database):  # noqa: F811
    codes = [signup(browser(BOT), f"bot{n}@signup.test").status_code for n in range(40)]
    assert codes == [202] * 20 + [429] * 20 and registrations(database) == 20
    assert signup(browser(HOME), "person@signup.test").status_code == 202  # others are not affected


def test_requests_at_the_same_moment_do_not_slip_past(browser, database):  # noqa: F811
    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(lambda n: signup(browser(BOT), f"par{n}@signup.test").status_code, range(35)))
    assert sorted(codes) == [202] * 20 + [429] * 15 and registrations(database) == 20


def test_the_pause_ends_by_itself(browser, database):  # noqa: F811
    for n in range(21):
        last = signup(browser(BOT), f"bot{n}@signup.test")
    assert last.status_code == 429 and 0 < int(last.headers["retry-after"]) <= 3600
    expire(database, 59)
    assert signup(browser(BOT), "later@signup.test").status_code == 429
    expire(database, 2)
    assert signup(browser(BOT), "later@signup.test").status_code == 202


def test_a_few_sign_ups_an_hour_apart_are_never_paused(browser, database):  # noqa: F811
    for n in range(30):
        assert signup(browser(HOME), f"slow{n}@signup.test").status_code == 202
        if n % 10 == 9:
            expire(database, 61)


def test_the_same_email_again_and_again(browser):  # noqa: F811
    assert [signup(browser(BOT), "same@signup.test").status_code for _ in range(7)] == [202] * 5 + [429] * 2
    assert signup(browser(BOT), "another@signup.test").status_code == 202  # only this email is paused at this address


def test_one_mailbox_is_not_flooded_from_many_addresses(browser, mail, database):  # noqa: F811
    """After ten emails in an hour, each further address can cause one. The real owner is never refused."""
    codes = [[signup(browser(f"203.0.113.{a}"), "target@signup.test").status_code for _ in range(4)] for a in range(8)]
    assert codes[0] == [202] * 4 and codes[-1] == [202, 429, 429, 429]
    assert len(mail.to("target@signup.test")) == 15  # 4 + 4 + 2, then one for each other address
    assert signup(browser(HOME), "target@signup.test").status_code == 202
    expire(database, 61)
    assert [signup(browser(HOME), "target@signup.test").status_code for _ in range(3)] == [202] * 3


def test_pausing_an_email_at_one_address_does_not_pause_it_elsewhere(browser, database):  # noqa: F811
    """Otherwise an attacker could keep somebody from signing up by asking for their email over and over."""
    for _ in range(9):
        last = signup(browser(BOT), "owner@signup.test")
    assert last.status_code == 429
    assert signup(browser(BOT), "owner@signup.test").status_code == 429
    assert signup(browser(HOME), "owner@signup.test").status_code == 202


def test_sign_up_limits_and_sign_in_limits_are_separate(browser):  # noqa: F811
    for n in range(25):
        signup(browser(HOME), f"bot{n}@signup.test")
    assert attempt(browser(HOME), password="BrainBridge@2026").status_code == 200


def test_distributed_sign_ups(browser, database):  # noqa: F811
    """Many addresses at once: each gets fewer, but a newcomer is never refused, and it returns to normal by itself."""
    codes = [[signup(browser(f"203.0.113.{a}"), f"d{a}-{n}@signup.test").status_code for n in range(6)] for a in range(30)]
    assert codes[0] == [202] * 6 and codes[-1] == [202] * 3 + [429] * 3
    assert signup(browser(HOME), "honest@signup.test").status_code == 202
    expire(database, 61)
    assert [signup(browser(HOME), f"after{n}@signup.test").status_code for n in range(6)] == [202] * 6


def test_mistakes_in_the_form_cost_no_attempt(browser):  # noqa: F811
    for _ in range(30):
        assert signup(browser(HOME), "typo@signup.test", password="short").status_code == 422
    assert signup(browser(HOME), "typo@signup.test").status_code == 202


def test_hosted_visitors_are_told_apart_and_headers_work_once(app, hosted, smtp, database):  # noqa: F811
    def send(header, email):
        client = TestClient(app, base_url="https://testserver", headers={"x-forwarded-for": "76.76.21.21", "x-bb-visitor": header})
        return signup(client, email).status_code

    codes = [send(sign(BOT, path="/api/auth/signup"), f"h{n}@signup.test") for n in range(22)]
    assert codes == [202] * 20 + [429] * 2
    assert send(sign(HOME, path="/api/auth/signup"), "home@signup.test") == 202
    from app import login_guard

    count = lambda ip: (database("SELECT attempts FROM login_attempts WHERE key = %s", (login_guard._key("signup-address", ip),)) or [(0,)])[0][0]  # noqa: E731
    used, before = sign("192.0.2.1", path="/api/auth/signup"), count("76.76.21.21")
    send(used, "r1@signup.test")
    assert send(used, "r2@signup.test") == 202  # a copy counts under the sender's own address
    assert send(sign("192.0.2.1"), "r3@signup.test") == 403  # signed for sign-in, so not valid here
    assert (count("192.0.2.1"), count("76.76.21.21")) == (1, before + 1)


def test_stored_keys_contain_no_email_or_address(browser, database):  # noqa: F811
    signup(browser(HOME), "private@signup.test")
    keys = [r[0] for r in database("SELECT key FROM login_attempts")]
    assert len(keys) >= 3 and all(len(k) == 64 and int(k, 16) for k in keys)


# ------------------------------------------------------------------ expired rows


def test_expired_rows_go_away_without_any_successful_sign_in(app, hosted, smtp, database):  # noqa: F811
    """Before: rows were deleted only after a successful sign-in, so an attacker could make the table grow for ever."""
    database("INSERT INTO login_attempts (key, attempts, window_start) SELECT 'old' || n, 1, now() - interval '4 hours' FROM generate_series(1, 250) n")
    database("INSERT INTO login_attempts (key, attempts, window_start, locked_until) VALUES ('paused', 9, now() - interval '4 hours', now() + interval '5 minutes')")
    old = lambda: database("SELECT count(*) FROM login_attempts WHERE key LIKE 'old%%'")[0][0]  # noqa: E731
    left = []
    for n in range(3):
        header = {"x-forwarded-for": "192.0.2.1", "x-bb-visitor": sign(f"203.0.113.{n}")}
        res = TestClient(app, base_url="https://testserver").post("/api/auth/login", json={"email": f"a{n}@x.test", "password": "x"}, headers=header)
        assert res.status_code == 401
        left.append(old())
    assert left == [150, 50, 0]
    assert database("SELECT 1 FROM login_attempts WHERE key = 'paused'")  # a pause that is still running is kept
    database("INSERT INTO login_attempts (key, attempts, window_start) VALUES ('old1', 1, now() - interval '4 hours')")
    http = TestClient(app, base_url="https://testserver", headers={"x-bb-visitor": sign(HOME, path="/api/auth/signup")})
    assert signup(http, "cleaner@signup.test").status_code == 202
    assert old() == 0


def test_rows_are_kept_longer_than_anything_that_needs_them(app):
    from app import login_guard as g
    from app import visitor_address

    limits = [v for v in vars(g).values() if isinstance(v, g.Limit)]
    assert len(limits) == 12
    assert g.KEEP_HOURS * 60 > max(x.window_minutes + x.pause_minutes for x in limits)
    assert g.KEEP_HOURS * 3600 > 2 * visitor_address.MAX_AGE_SECONDS


def test_cleaning_up_does_not_make_attempts_wait_for_each_other(browser, database):  # noqa: F811
    database("INSERT INTO login_attempts (key, attempts, window_start) SELECT 'old' || n, 1, now() - interval '4 hours' FROM generate_series(1, 600) n")
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda n: attempt(browser(f"203.0.113.{n % 24}"), f"p{n}@acme.test").status_code, range(96)))
    assert codes == [401] * 96
