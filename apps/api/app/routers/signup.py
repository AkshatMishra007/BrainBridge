"""Creating a workspace. An account exists only after its email address has been confirmed.

  1. POST /auth/signup stores a pending registration and sends a link. Nobody is signed in and no account is created.
  2. POST /auth/verify, with the link's token and the password chosen in step 1, creates the workspace and signs in.
     POST /auth/resend sends a new link, which replaces the previous one.

Why the password again: the link proves access to the mailbox, the password proves who started the registration.
Otherwise somebody could register another person's address with a password of their own and wait for that person to click.

Steps 1 and "resend" give the same answer, and do the same work, whether or not the address has an account. If it has one,
the email says so instead of containing a link. Only the owner of the mailbox learns the difference.
"""
from __future__ import annotations

import logging
import secrets

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from .. import login_guard
from ..common import HttpError, audit, new_id
from ..db import one, tx
from ..mailer import MailError, mailer, problem, website_url
from ..security import hash_password, keyed_hash, verify_password
from .auth import _account_fields, _insert_user, _too_many, _with_cookie, js_str, session_info

log = logging.getLogger("brainbridge")

router = APIRouter(prefix="/api/auth")

LINK_HOURS = 24
KEEP_DAYS = 7  # an expired link can still be exchanged for a new one until then
ACCEPTED = "Check your email. We sent a message that tells you how to continue."
BAD_LINK = "This link does not work any more. Links can be used once and expire after 24 hours."

CONFIRM = """Hello,

somebody, probably you, started a BrainBridge workspace with this email address. To finish, open this link within
{hours} hours and enter the password you chose:

{url}/verify#token={token}

If it was not you, ignore this email. Nothing is created without the link and that password.
"""
ALREADY = """Hello,

somebody, probably you, tried to start a BrainBridge workspace with this email address. You already have an account, so
nothing was changed. You can sign in here:

{url}/login

If it was not you, you can ignore this email.
"""


def _token_hash(token: str) -> str:
    return keyed_hash("signup-link", token)


def _require_mail() -> None:
    reason = problem()
    if reason:
        log.error("Sign-up is closed because email cannot be sent: %s. See docs/DEPLOYMENT.md.", reason)
        raise HttpError(503, "New workspaces cannot be created at the moment. Please try again later.")


def _send_link(registration: str, email: str) -> None:
    """Gives the registration a new link and sends it. The previous link stops working."""
    token = secrets.token_urlsafe(32)
    with tx() as conn:
        taken = bool(one(conn, "SELECT 1 AS x FROM users WHERE lower(email) = %s", (email,)))
        conn.execute(
            "UPDATE pending_signups SET token_hash = %s, expires_at = now() + make_interval(hours => %s) WHERE id = %s",
            (None if taken else _token_hash(token), LINK_HOURS, registration),
        )
    subject = "Your BrainBridge account" if taken else "Confirm your email for BrainBridge"
    # Only fixed text: names typed by a stranger could turn this into an email that carries their message.
    text = (ALREADY if taken else CONFIRM).format(url=website_url(), token=token, hours=LINK_HOURS)
    try:
        mailer().send(email, subject, text)
    except MailError as e:
        log.error("The email for registration %s was not sent: %s", registration[:6], e)
        raise HttpError(503, "The email could not be sent. Please check the address or try again later.") from None


def _accepted(registration: str) -> JSONResponse:
    return JSONResponse({"registration": registration, "message": ACCEPTED}, status_code=202)


@router.post("/signup", status_code=202)
def signup(request: Request, body: dict = Body(default={})):
    # Mistakes in the form are answered first: they cost no attempt and say nothing about existing accounts.
    name, email, password = _account_fields(body)
    if not email.isascii() or any(c in email for c in ',;:<>()[]"\\') or len(email) > 254:
        raise HttpError(422, "Enter a valid email address.")
    org_name = js_str(body.get("organization")).strip()
    if len(org_name) < 2:
        raise HttpError(422, "Enter your organization name.")
    _require_mail()
    wait = login_guard.register_signup(request, email)
    if wait:
        return _too_many("sign-up", wait)
    registration, password_hash = secrets.token_urlsafe(16), hash_password(password)
    with tx() as conn:
        conn.execute(
            """INSERT INTO pending_signups (id, email, name, organization_name, password_hash, expires_at)
               VALUES (%s, %s, %s, %s, %s, now())""",
            (registration, email, name, org_name, password_hash),
        )
        conn.execute(
            """DELETE FROM pending_signups WHERE id IN (
                 SELECT id FROM pending_signups WHERE expires_at < now() - make_interval(days => %s)
                 ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED)""",
            (KEEP_DAYS,),
        )
    _send_link(registration, email)
    return _accepted(registration)


@router.post("/resend", status_code=202)
def resend(request: Request, body: dict = Body(default={})):
    """For {"registration": ...} from the sign-up answer, or {"token": ...} from an expired link. Always goes to the
    address of that registration; the request cannot name another one."""
    _require_mail()
    registration, token = js_str(body.get("registration")), js_str(body.get("token"))
    with tx() as conn:
        pending = one(conn, "SELECT id, email FROM pending_signups WHERE id = %s OR token_hash = %s", (registration, _token_hash(token)))
    wait = login_guard.register_signup(request, pending["email"] if pending else "")
    if wait:
        return _too_many("sign-up", wait)
    if pending:
        _send_link(pending["id"], pending["email"])
    return _accepted(registration)


@router.post("/verify", status_code=201)
def verify(body: dict = Body(default={})):
    token_hash = _token_hash(js_str(body.get("token")))
    with tx() as conn:
        pending = one(conn, "SELECT * FROM pending_signups WHERE token_hash = %s AND expires_at > now()", (token_hash,))
    if not pending:
        raise HttpError(400, BAD_LINK)
    wait = login_guard.register_verification(token_hash)
    if wait:
        return _too_many("password", wait)
    if not verify_password(js_str(body.get("password")), pending["password_hash"]):
        raise HttpError(401, "That is not the password you chose when you signed up.")
    with tx() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(424244, hashtext(%s))", (pending["email"],))  # one at a time per address
        used = conn.execute("DELETE FROM pending_signups WHERE token_hash = %s AND expires_at > now()", (token_hash,)).rowcount
        if not used:
            raise HttpError(400, BAD_LINK)
        org_id, user_id = new_id("org"), new_id("u")
        conn.execute("INSERT INTO organizations (id, name, plan) VALUES (%s, %s, 'Trial')", (org_id, pending["organization_name"]))
        _insert_user(conn, user_id, org_id, pending["name"], pending["email"], "Admin", "Administration", pending["password_hash"])
        conn.execute("DELETE FROM pending_signups WHERE email = %s", (pending["email"],))  # other registrations of this address
        audit(conn, org_id, user_id, "Organization created", f"{pending['name']} created {pending['organization_name']}", "success")
        info = session_info(conn, user_id)
    return _with_cookie(info, user_id, 201)
