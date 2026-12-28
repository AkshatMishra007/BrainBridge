"""Slows down password guessing without letting an attacker lock the real owner out.

No account is ever locked as a whole. Attempts are counted separately for:
  * a known browser: one that has signed in to this account before. It carries a signed `bb_device` cookie and has its
    own allowance, so nobody else's guessing can block it;
  * an unknown browser, by account + address: a few mistakes start a short pause for that pair only;
  * an address across all accounts: stops one machine from trying many accounts;
  * an account across all addresses: never blocks anyone. When many addresses guess at one account, each address gets
    fewer guesses and a longer pause, while a correct first attempt from a new address still works.

Attempts are counted in PostgreSQL, so the limits are shared by every API process, and before the password is checked,
so parallel requests cannot slip past. Email and network addresses are stored only as hashes keyed with the server
secret, and passwords not at all.
Every reply is the same whether or not the account exists.

Creating a workspace is limited as well, by address, and so is the number of emails it causes. Nothing is limited by email alone or for everybody at once, because an
attacker could use that to keep others from signing up. When very many sign-ups arrive from many addresses, each address
gets fewer, but never none. Every pause ends by itself.
"""
from __future__ import annotations

import logging
import os
from typing import NamedTuple

import psycopg
from fastapi import Request

from .common import audit
from .db import one, tx
from .mailer import problem as mail_problem
from .security import DEVICE_COOKIE, MIN_SECRET_LENGTH, keyed_hash, read_device_token, uses_default_secret
from .visitor_address import visitor

log = logging.getLogger("brainbridge")

WINDOW_MINUTES = 15


class Limit(NamedTuple):
    attempts: int
    pause_minutes: int
    window_minutes: int = WINDOW_MINUTES


KNOWN_BROWSER = Limit(5, 5)
PER_ADDRESS = Limit(5, 5)  # one account from one address
PER_ADDRESS_UNDER_ATTACK = Limit(2, 15)
ADDRESS_ALL_ACCOUNTS = Limit(50, 5)
ATTACK_THRESHOLD = 20  # attempts on one account from unknown browsers within the window

SIGNUP_WINDOW = 60
SIGNUP_PER_ADDRESS = Limit(20, 60, SIGNUP_WINDOW)  # enough for a class or an office behind one address
SIGNUP_PER_ADDRESS_IN_FLOOD = Limit(3, 60, SIGNUP_WINDOW)
SIGNUP_SAME_EMAIL = Limit(5, 15, SIGNUP_WINDOW)  # one email from one address; "send it again" counts as well
SIGNUP_CROWDED_MAILBOX = Limit(1, 60, SIGNUP_WINDOW)  # the same, once one mailbox has been sent many emails
MAILBOX_THRESHOLD = 10  # emails to one mailbox within the window
VERIFY_PASSWORD = Limit(5, 15)  # passwords tried with one confirmation link
OWN_PASSWORD = Limit(5, 15)  # wrong current passwords when somebody who is signed in changes theirs
INVITATIONS = Limit(50, 60, 60)  # emails one workspace can cause by inviting people
TAKEN_EMAILS = Limit(10, 60, 60)  # addresses that already have an account, tried by the Admins of one workspace
SIGNUP_FLOOD_THRESHOLD = 60  # sign-ups from all addresses together within the window

# Rows are deleted after this time. It must exceed every window plus its pause, and the life of a visitor signature.
KEEP_HOURS = 3


def _key(kind: str, *parts: str) -> str:
    return keyed_hash("login", kind, *parts)


def _count(conn: psycopg.Connection, key: str, limit: Limit | None, window: int = WINDOW_MINUTES) -> tuple[int, int, bool]:
    """Counts one attempt: (attempts in the window, seconds left to wait, whether this attempt started the pause).
    Without a limit it only counts."""
    row = conn.execute(
        """
        INSERT INTO login_attempts AS a (key, attempts) VALUES (%(key)s, 1)
        ON CONFLICT (key) DO UPDATE SET
          attempts = CASE
            WHEN a.locked_until > now() THEN a.attempts
            WHEN a.locked_until IS NOT NULL OR a.window_start < now() - make_interval(mins => %(window)s) THEN 1
            ELSE a.attempts + 1 END,
          window_start = CASE
            WHEN a.locked_until > now() THEN a.window_start
            WHEN a.locked_until IS NOT NULL OR a.window_start < now() - make_interval(mins => %(window)s) THEN now()
            ELSE a.window_start END,
          locked_until = CASE
            WHEN a.locked_until > now() THEN a.locked_until
            WHEN a.locked_until IS NULL AND a.window_start >= now() - make_interval(mins => %(window)s)
                 AND a.attempts + 1 > %(limit)s THEN now() + make_interval(mins => %(pause)s)
            ELSE NULL END
        RETURNING attempts, ceil(extract(epoch FROM locked_until - now()))::int AS wait,
                  locked_until = now() + make_interval(mins => %(pause)s) AS started
        """,
        {
            "key": key, "window": limit.window_minutes if limit else window,
            "limit": limit.attempts if limit else 2_000_000_000, "pause": limit.pause_minutes if limit else 0,
        },
    ).fetchone()
    return row["attempts"], (max(1, row["wait"]) if row["wait"] is not None else 0), bool(row["started"])


def _reached(conn: psycopg.Connection, key: str, threshold: int, window: int = WINDOW_MINUTES) -> bool:
    row = one(
        conn,
        "SELECT attempts >= %s AS yes FROM login_attempts WHERE key = %s AND window_start >= now() - make_interval(mins => %s)",
        (threshold, key, window),
    )
    return bool(row and row["yes"])


def _forget_expired(conn: psycopg.Connection) -> None:
    """Runs with every attempt, successful or not. An attempt adds at most five rows and removes up to a hundred, so the
    table holds only the last few hours. Called last and skipping locked rows, so that attempts never wait for each other."""
    conn.execute(
        """DELETE FROM login_attempts WHERE key IN (
             SELECT key FROM login_attempts
             WHERE window_start < now() - make_interval(hours => %s) AND (locked_until IS NULL OR locked_until < now())
             ORDER BY window_start LIMIT 100 FOR UPDATE SKIP LOCKED)""",
        (KEEP_HOURS,),
    )


def _keys(conn: psycopg.Connection, request: Request, email: str) -> dict[str, str]:
    address = visitor(conn, request)
    device = read_device_token(request.cookies.get(DEVICE_COOKIE), email)
    if device:
        return {"browser": _key("browser", email, device)}
    return {"pair": _key("pair", email, address), "account": _key("account", email), "address": _key("address", address)}


def check_configuration() -> None:
    """Called when the API starts. Names settings, never their values."""
    if uses_default_secret():
        log.warning("AUTH_SECRET is not set. A public default is in use, which is only acceptable on your own machine.")
    for name in ("AUTH_SECRET", "PROXY_SECRET"):
        if 0 < len(os.environ.get(name, "")) < MIN_SECRET_LENGTH:
            log.warning("%s is shorter than %s characters. Use a long random value.", name, MIN_SECRET_LENGTH)
    reason = mail_problem()
    if reason:
        log.warning("Sign-up is closed because email cannot be sent: %s. Everything else works. See docs/DEPLOYMENT.md.", reason)


def register_attempt(request: Request, email: str) -> int:
    """Counts a sign-in attempt. Returns 0 when it may go ahead, otherwise the seconds to wait."""
    with tx() as conn:
        wait = _count_sign_in(conn, request, email)
        _forget_expired(conn)
    return wait


def _count_sign_in(conn: psycopg.Connection, request: Request, email: str) -> int:
    keys = _keys(conn, request, email)
    if "browser" in keys:
        _, wait, started = _count(conn, keys["browser"], KNOWN_BROWSER)
        if started:
            _record(conn, email, "Sign-in paused", "Repeated failed sign-in attempts for {name}")
        return wait
    attack = _reached(conn, keys["account"], ATTACK_THRESHOLD)
    _, wait, started = _count(conn, keys["pair"], PER_ADDRESS_UNDER_ATTACK if attack else PER_ADDRESS)
    if wait:  # a paused pair adds nothing to the other counters
        if started and not attack:
            _record(conn, email, "Sign-in paused", "Repeated failed sign-in attempts for {name}")
        return wait
    _, wait, _ = _count(conn, keys["address"], ADDRESS_ALL_ACCOUNTS)
    if wait:
        return wait
    attempts, _, _ = _count(conn, keys["account"], None)
    if attempts == ATTACK_THRESHOLD:
        _record(conn, email, "Unusual sign-in attempts", "Many failed sign-in attempts for {name}. Limits were tightened; the account is not locked")
    return 0


def register_signup(request: Request, email: str, kind: str = "signup") -> int:
    """Counts an attempt to create a workspace (or, with kind "forgot", a request for a new password), before anything
    looks up the email, so that the limits say nothing about which accounts exist. Returns 0 when it may go ahead,
    otherwise the seconds to wait."""
    with tx() as conn:
        wait = _count_sign_up(conn, visitor(conn, request), email, kind)
        _forget_expired(conn)
    return wait


def _count_sign_up(conn: psycopg.Connection, address: str, email: str, kind: str = "signup") -> int:
    mailbox = _key("signup-mailbox", email)
    crowded = _reached(conn, mailbox, MAILBOX_THRESHOLD, SIGNUP_WINDOW)
    _, wait, _ = _count(conn, _key(f"{kind}-email", email, address), SIGNUP_CROWDED_MAILBOX if crowded else SIGNUP_SAME_EMAIL)
    if wait:
        return wait
    everyone = _key(f"{kind}-total")
    flood = _reached(conn, everyone, SIGNUP_FLOOD_THRESHOLD, SIGNUP_WINDOW)
    limit = SIGNUP_PER_ADDRESS_IN_FLOOD if flood else SIGNUP_PER_ADDRESS
    _, wait, _ = _count(conn, _key(f"{kind}-address", address), limit)
    if wait:
        return wait
    _count(conn, mailbox, None, SIGNUP_WINDOW)
    attempts, _, _ = _count(conn, everyone, None, SIGNUP_WINDOW)
    if attempts == SIGNUP_FLOOD_THRESHOLD:
        log.warning("Many %s requests within an hour. Each address now gets fewer.", kind)
    return 0


def register_verification(token_hash: str) -> int:
    with tx() as conn:
        _, wait, _ = _count(conn, _key("verify", token_hash), VERIFY_PASSWORD)
    return wait


def register_own_password(user_id: str) -> int:
    with tx() as conn:
        _, wait, _ = _count(conn, _key("own-password", user_id), OWN_PASSWORD)
    return wait


def forget_own_password_attempts(conn: psycopg.Connection, user_id: str) -> None:
    conn.execute("DELETE FROM login_attempts WHERE key = %s", (_key("own-password", user_id),))


def register_invitation(org_id: str, email: str) -> int:
    """One mailbox can only be sent a few emails an hour, and one workspace only a limited number in total."""
    with tx() as conn:
        _, wait, _ = _count(conn, _key("invite-email", org_id, email), SIGNUP_SAME_EMAIL)
        if not wait:
            _, wait, _ = _count(conn, _key("invite-org", org_id), INVITATIONS)
    return wait


def register_taken_email(org_id: str) -> None:
    with tx() as conn:  # a transaction of its own, because the request itself ends with an error
        _count(conn, _key("taken-emails", org_id), TAKEN_EMAILS)


def adding_people_paused(org_id: str) -> int:
    with tx() as conn:
        row = one(
            conn, "SELECT ceil(extract(epoch FROM locked_until - now()))::int AS wait FROM login_attempts WHERE key = %s AND locked_until > now()",
            (_key("taken-emails", org_id),),
        )
    return max(1, row["wait"]) if row else 0


def _record(conn: psycopg.Connection, email: str, action: str, detail: str) -> None:
    user = one(conn, "SELECT organization_id, name FROM users WHERE lower(email) = %s", (email,))
    if user:
        audit(conn, user["organization_id"], None, action, detail.format(name=user["name"]), "critical")


def clear_attempts(conn: psycopg.Connection, request: Request, email: str) -> None:
    """After a successful sign-in: this browser starts fresh, and the attempt is taken back from the shared counters.
    The shared counters are not reset, or an attacker could clear them with an account of their own."""
    keys = _keys(conn, request, email)
    conn.execute(
        "DELETE FROM login_attempts WHERE key = ANY(%s)",
        ([k for name, k in keys.items() if name in ("browser", "pair")],),
    )
    conn.execute(
        "UPDATE login_attempts SET attempts = greatest(attempts - 1, 0) WHERE key = ANY(%s)",
        ([k for name, k in keys.items() if name in ("account", "address")],),
    )
