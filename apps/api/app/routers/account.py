"""A person's own password, and joining a workspace by invitation. Creating a workspace is in signup.py.

  * POST /auth/password  somebody who is signed in chooses a new password, after giving the current one
  * POST /auth/forgot    sends a link. The answer, and the work done, are the same whether or not there is an account
  * POST /auth/reset     with the link's token: sets the new password and signs in
  * /invitations         an Admin invites an address; POST /auth/invitation and /auth/join are for the invited person

A new password ends every other session of the account. Links are single use, and only a keyed hash of them is stored.
"""
from __future__ import annotations

import logging
import secrets
import time

import psycopg
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from .. import login_guard
from ..common import ROLES, HttpError, User, audit, current_user, fmt_date, name_of, new_id, require_role
from ..db import all_, one, tx
from ..mailer import MailError, mailer, problem, website_url
from ..security import hash_password, keyed_hash, verify_password
from ..seed import demo_exists, demo_wanted
from .auth import EMAIL_RE, _insert_user, _too_many, _with_cookie, check_name, check_password, js_str, session_info
from .documents import max_file_bytes

log = logging.getLogger("brainbridge")

router = APIRouter(prefix="/api")

RESET_HOURS = 1
INVITE_DAYS = 7
SENT = "If this address has an account, a message with a link is on its way."
BAD_LINK = "This link does not work any more. Ask for a new one."

# Only fixed text, like the emails in signup.py: names typed by somebody else could turn it into their message.
RESET = """Hello,

somebody, probably you, asked for a new password for your BrainBridge account. To choose one, open this link within
{hours} hour:

{url}/reset#token={token}

If it was not you, ignore this email. Your password stays as it is.
"""
NO_ACCOUNT = """Hello,

somebody, probably you, asked for a new BrainBridge password with this email address, but there is no active account for it.
If your organization uses BrainBridge, ask its Admin to invite you.

If it was not you, you can ignore this email.
"""
INVITE = """Hello,

you have been invited to a BrainBridge workspace. Open this link within {days} days to see who invited you, and to choose
a password if you want to join:

{url}/join#token={token}

If you did not expect this, ignore this email. No account is created without the link.
"""


def _token_hash(purpose: str, token: str) -> str:
    return keyed_hash(purpose, token)


def _require_mail(action: str) -> None:
    reason = problem()
    if reason:
        log.error("Email cannot be sent: %s. See docs/DEPLOYMENT.md.", reason)
        raise HttpError(503, f"{action} needs email, which is not set up on this server.")


def _send(to: str, subject: str, text: str) -> None:
    try:
        mailer().send(to, subject, text)
    except MailError as e:
        log.error("An email was not sent: %s", e)
        raise HttpError(503, "The email could not be sent. Please try again later.") from None


def set_password(conn: psycopg.Connection, user_id: str, password: str) -> None:
    """Every session issued before now ends. The time is this machine's, which also stamps the sessions."""
    conn.execute(
        "UPDATE users SET password_hash = %s, sessions_valid_from = to_timestamp(%s) WHERE id = %s",
        (hash_password(password), int(time.time() * 1000) / 1000, user_id),
    )
    conn.execute("DELETE FROM password_links WHERE user_id = %s", (user_id,))


@router.get("/auth/options")
def options():
    """What the sign-in pages can offer on this server. Public."""
    with tx() as conn:
        demo = demo_wanted() and demo_exists(conn)
    return {"demo": demo, "email": problem() is None, "maxUploadBytes": max_file_bytes()}


@router.post("/auth/password")
def change_password(body: dict = Body(default={}), user: User = Depends(current_user)):
    new = js_str(body.get("password"))
    check_password(new)
    wait = login_guard.register_own_password(user.id)
    if wait:
        return _too_many("password", wait)
    with tx() as conn:
        row = one(conn, "SELECT password_hash FROM users WHERE id = %s FOR UPDATE", (user.id,))
        if not verify_password(js_str(body.get("current")), row["password_hash"]):
            raise HttpError(403, "The current password is not right.")
        set_password(conn, user.id, new)
        login_guard.forget_own_password_attempts(conn, user.id)
        audit(conn, user.org_id, user.id, "Password changed", f"{user.name} chose a new password", "info")
        info = session_info(conn, user.id)
    return _with_cookie(info, user.id, 200)


@router.post("/auth/forgot", status_code=202)
def forgot(request: Request, body: dict = Body(default={})):
    email = js_str(body.get("email")).strip().lower()
    if not EMAIL_RE.match(email) or not email.isascii() or any(c in email for c in ',;:<>()[]"\\') or len(email) > 254:
        raise HttpError(422, "Enter a valid email address.")
    _require_mail("A new password")
    wait = login_guard.register_signup(request, email, "forgot")
    if wait:
        return _too_many("password", wait)
    token = secrets.token_urlsafe(32)
    with tx() as conn:
        u = one(conn, "SELECT id FROM users WHERE lower(email) = %s AND disabled_at IS NULL", (email,))
        conn.execute("DELETE FROM password_links WHERE expires_at < now() OR user_id = %s", (u["id"] if u else None,))
        conn.execute(
            """INSERT INTO password_links (token_hash, user_id, expires_at)
               SELECT %s, id, now() + make_interval(hours => %s) FROM users WHERE id = %s""",
            (_token_hash("password-link", token), RESET_HOURS, u["id"] if u else None),
        )
    _send(email, "Your new BrainBridge password", (RESET if u else NO_ACCOUNT).format(url=website_url(), token=token, hours=RESET_HOURS))
    return JSONResponse({"message": SENT}, status_code=202)


@router.post("/auth/reset")
def reset(body: dict = Body(default={})):
    password = js_str(body.get("password"))
    check_password(password)
    with tx() as conn:
        link = conn.execute(
            "DELETE FROM password_links WHERE token_hash = %s AND expires_at > now() RETURNING user_id",
            (_token_hash("password-link", js_str(body.get("token"))),),
        ).fetchone()
        u = link and one(conn, "SELECT id, organization_id, name FROM users WHERE id = %s AND disabled_at IS NULL FOR UPDATE", (link["user_id"],))
        if not u:
            raise HttpError(400, BAD_LINK)
        set_password(conn, u["id"], password)
        audit(conn, u["organization_id"], u["id"], "Password changed", f"{u['name']} chose a new password by email", "info")
        info = session_info(conn, u["id"])
    return _with_cookie(info, u["id"], 200)


# ------------------------------------------------------------------ invitations


def _invitation(conn: psycopg.Connection, i: dict) -> dict:
    return {
        "id": i["id"], "email": i["email"], "role": i["role"], "team": i["team"], "invitedBy": name_of(conn, i["invited_by"]),
        "expires": fmt_date(i["expires_at"]), "expired": i["expired"],
    }


_SELECT = "SELECT *, expires_at < now() AS expired FROM invitations"


def _send_invitation(user: User, invitation_id: str) -> dict:
    """A new link for an invitation. The previous one stops working."""
    token = secrets.token_urlsafe(32)
    with tx() as conn:
        conn.execute(
            "UPDATE invitations SET token_hash = %s, expires_at = now() + make_interval(days => %s) WHERE id = %s AND organization_id = %s",
            (_token_hash("invitation", token), INVITE_DAYS, invitation_id, user.org_id),
        )
        i = one(conn, f"{_SELECT} WHERE id = %s AND organization_id = %s", (invitation_id, user.org_id))
    if not i:
        raise HttpError(404, "Invitation not found")
    _send(i["email"], "You are invited to BrainBridge", INVITE.format(url=website_url(), token=token, days=INVITE_DAYS))
    with tx() as conn:
        return _invitation(conn, i)


@router.get("/invitations")
def list_invitations(user: User = Depends(current_user)):
    require_role(user, ["Admin"], "see invitations")
    with tx() as conn:
        rows = all_(conn, f"{_SELECT} WHERE organization_id = %s ORDER BY created_at DESC", (user.org_id,))
        return [_invitation(conn, i) for i in rows]


@router.post("/invitations", status_code=201)
def invite(body: dict = Body(default={}), user: User = Depends(current_user)):
    require_role(user, ["Admin"], "invite people")
    email = js_str(body.get("email")).strip().lower()
    if not EMAIL_RE.match(email) or not email.isascii() or any(c in email for c in ',;:<>()[]"\\') or len(email) > 254:
        raise HttpError(422, "Enter a valid email address.")
    role = body.get("role") or "Employee"
    if role not in ROLES:
        raise HttpError(422, "Unknown role.")
    _require_mail("An invitation")
    wait = login_guard.adding_people_paused(user.org_id) or login_guard.register_invitation(user.org_id, email)
    if wait:
        return _too_many("invitation", wait)
    with tx() as conn:
        if one(conn, "SELECT 1 AS x FROM users WHERE lower(email) = %s", (email,)):
            login_guard.register_taken_email(user.org_id)
            raise HttpError(409, "An account with this email already exists.")
        row = conn.execute(
            """INSERT INTO invitations (id, organization_id, email, role, team, invited_by, expires_at) VALUES (%s,%s,%s,%s,%s,%s, now())
               ON CONFLICT (organization_id, email) DO UPDATE SET role = excluded.role, team = excluded.team, invited_by = excluded.invited_by
               RETURNING id""",
            (new_id("inv"), user.org_id, email, role, js_str(body.get("team")).strip()[:80] or "General", user.id),
        ).fetchone()
        audit(conn, user.org_id, user.id, "Person invited", f"{user.name} invited somebody as {role}", "violet")
    return _send_invitation(user, row["id"])


@router.post("/invitations/{invitation_id}/resend")
def resend_invitation(invitation_id: str, user: User = Depends(current_user)):
    require_role(user, ["Admin"], "invite people")
    _require_mail("An invitation")
    with tx() as conn:
        i = one(conn, "SELECT email FROM invitations WHERE id = %s AND organization_id = %s", (invitation_id, user.org_id))
    if not i:
        raise HttpError(404, "Invitation not found")
    wait = login_guard.register_invitation(user.org_id, i["email"])
    if wait:
        return _too_many("invitation", wait)
    return _send_invitation(user, invitation_id)


@router.delete("/invitations/{invitation_id}")
def withdraw_invitation(invitation_id: str, user: User = Depends(current_user)):
    require_role(user, ["Admin"], "withdraw invitations")
    with tx() as conn:
        if not conn.execute("DELETE FROM invitations WHERE id = %s AND organization_id = %s", (invitation_id, user.org_id)).rowcount:
            raise HttpError(404, "Invitation not found")
    return {"ok": True}


_OPEN = """SELECT i.*, o.name AS organization, u.name AS inviter FROM invitations i JOIN organizations o ON o.id = i.organization_id
           LEFT JOIN users u ON u.id = i.invited_by WHERE i.token_hash = %s AND i.expires_at > now()"""


@router.post("/auth/invitation")
def read_invitation(body: dict = Body(default={})):
    """What the link offers. The token travels in the body, never in an address that servers write to their logs."""
    with tx() as conn:
        i = one(conn, _OPEN, (_token_hash("invitation", js_str(body.get("token"))),))
    if not i:
        raise HttpError(400, "This invitation does not work any more. Ask the Admin who invited you for a new one.")
    return {"organization": i["organization"], "invitedBy": i["inviter"], "email": i["email"], "role": i["role"], "team": i["team"]}


@router.post("/auth/join", status_code=201)
def join(body: dict = Body(default={})):
    name, password = js_str(body.get("name")).strip(), js_str(body.get("password"))
    check_name(name)
    check_password(password)
    with tx() as conn:
        i = one(conn, _OPEN + " FOR UPDATE OF i", (_token_hash("invitation", js_str(body.get("token"))),))
        if not i:
            raise HttpError(400, "This invitation does not work any more. Ask the Admin who invited you for a new one.")
        user_id = new_id("u")
        _insert_user(conn, user_id, i["organization_id"], name, i["email"], i["role"], i["team"], hash_password(password))
        # The address is confirmed now, so other invitations and unfinished registrations for it are over.
        conn.execute("DELETE FROM invitations WHERE email = %s", (i["email"],))
        conn.execute("DELETE FROM pending_signups WHERE email = %s", (i["email"],))
        audit(conn, i["organization_id"], user_id, "Teammate added", f"{name} joined as {i['role']}", "violet")
        info = session_info(conn, user_id)
    return _with_cookie(info, user_id, 201)
