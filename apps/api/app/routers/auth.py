"""Sign-in, sessions, people management, demo reset and health (port of auth/session/users/admin/healthz routes)."""
from __future__ import annotations

import os
import re

import psycopg

from .. import ai_provider
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from .. import embeddings, login_guard
from ..common import ROLES, HttpError, User, audit, current_user, new_id, now, org_settings, require_role, visibility_sql
from ..db import all_, one, read, tx
from ..security import (
    DEVICE_COOKIE, DEVICE_DAYS, SESSION_COOKIE, SESSION_DAYS, create_device_token, create_session_token, hash_password,
    is_production, read_session_token, session_expiry, session_fingerprint, verify_password,
)

router = APIRouter(prefix="/api")

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def js_str(v) -> str:
    if v is None:
        return ""
    if v is True:
        return "true"
    if v is False:
        return "false"
    return str(v)


def session_info(conn, user_id: str) -> dict:
    u = one(conn, "SELECT id, organization_id, name, email, role, team FROM users WHERE id = %s", (user_id,))
    org = one(conn, "SELECT id, name, plan FROM organizations WHERE id = %s", (u["organization_id"],))
    return {
        "user": {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"], "team": u["team"]},
        "org": {"id": org["id"], "name": org["name"], "plan": org["plan"]},
        "settings": org_settings(conn, org["id"]),
    }


def _with_cookie(data: dict, user_id: str, status: int) -> JSONResponse:
    res = JSONResponse(data, status_code=status)
    res.set_cookie(
        SESSION_COOKIE, create_session_token(user_id), httponly=True, samesite="lax",
        secure=is_production(), path="/", max_age=SESSION_DAYS * 86_400,
    )
    # Remembers the browser, so that somebody else's wrong guesses cannot stop its owner from signing in.
    res.set_cookie(
        DEVICE_COOKIE, create_device_token(data["user"]["email"].lower()), httponly=True, samesite="lax",
        secure=is_production(), path="/api/auth", max_age=DEVICE_DAYS * 86_400,
    )
    return res


_unused_hash: str | None = None


def _password_matches(password: str, stored: str | None) -> bool:
    """Does the same work when the account does not exist, so the response time does not reveal it."""
    global _unused_hash
    if stored is None:
        if _unused_hash is None:
            _unused_hash = hash_password(os.urandom(16).hex())
        verify_password(password, _unused_hash)
        return False
    return verify_password(password, stored)


def check_name(name: str) -> None:
    if len(name) < 2:
        raise HttpError(422, "Enter your full name.")
    if len(name) > 100:
        raise HttpError(422, "The name is too long.")


def check_password(password: str) -> None:
    if len(password) < 8:
        raise HttpError(422, "Password must be at least 8 characters.")
    if len(password) > 256:
        raise HttpError(422, "Password must be at most 256 characters.")


def _account_fields(body: dict) -> tuple[str, str, str]:
    name = js_str(body.get("name")).strip()
    email = js_str(body.get("email")).strip().lower()
    password = js_str(body.get("password"))
    check_name(name)
    if not EMAIL_RE.match(email):
        raise HttpError(422, "Enter a valid email address.")
    check_password(password)
    return name, email, password


def _insert_user(conn, *values: str) -> None:
    """values: id, organization_id, name, email, role, team, password hash."""
    if one(conn, "SELECT 1 AS x FROM users WHERE lower(email) = %s", (values[3],)):
        raise HttpError(409, "An account with this email already exists.")
    try:  # the database allows each email once, so of two requests at the same moment only one succeeds
        conn.execute("INSERT INTO users (id, organization_id, name, email, role, team, password_hash) VALUES (%s,%s,%s,%s,%s,%s,%s)", values)
    except psycopg.errors.UniqueViolation:
        raise HttpError(409, "An account with this email already exists.") from None


def _too_many(what: str, wait: int) -> JSONResponse:
    minutes = -(-wait // 60)
    return JSONResponse(
        {"error": f"Too many {what} attempts. Please wait {minutes} minute{'' if minutes == 1 else 's'} and try again."},
        status_code=429, headers={"Retry-After": str(wait)},
    )


def _public(u: dict) -> dict:
    return {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"], "team": u["team"]}


@router.post("/auth/login")
def login(request: Request, body: dict = Body(default={})):
    email = js_str(body.get("email")).strip().lower()
    wait = login_guard.register_attempt(request, email)
    if wait:
        return _too_many("sign-in", wait)
    with tx() as conn:
        u = one(conn, "SELECT id, password_hash, disabled_at FROM users WHERE lower(email) = %s", (email,))
        if not _password_matches(js_str(body.get("password")), u["password_hash"] if u else None):
            raise HttpError(401, "Incorrect email or password.")
        if u["disabled_at"]:  # said only to somebody who knows the password
            raise HttpError(403, "This account has been deactivated. Ask an Admin of your workspace.")
        login_guard.clear_attempts(conn, request, email)
        info = session_info(conn, u["id"])
    return _with_cookie(info, u["id"], 200)


@router.post("/auth/logout")
def logout(request: Request):
    """Ends the session on the server, so a copy of the cookie stops working too."""
    token = request.cookies.get(SESSION_COOKIE)
    if read_session_token(token):
        with tx() as conn:
            conn.execute(
                "INSERT INTO revoked_sessions (token_hash, expires_at) VALUES (%s, to_timestamp(%s)) ON CONFLICT DO NOTHING",
                (session_fingerprint(token), session_expiry(token)),
            )
            conn.execute("DELETE FROM revoked_sessions WHERE expires_at < now()")
    res = JSONResponse({"ok": True}, status_code=200)
    res.set_cookie(
        SESSION_COOKIE, "", httponly=True, samesite="lax", secure=is_production(), path="/", max_age=0,
    )
    return res


@router.get("/session")
def session(user: User = Depends(current_user)):
    with read() as conn:
        return session_info(conn, user.id)


@router.get("/users")
def list_users(user: User = Depends(current_user)):
    where, params = visibility_sql(user, "k")
    with read() as conn:
        rows = all_(
            conn,
            f"""SELECT u.id, u.organization_id, u.name, u.email, u.role, u.team, u.disabled_at IS NULL AS active,
                      (SELECT count(*) FROM knowledge_items k WHERE k.owner_id = u.id AND {where}) AS owned
               FROM users u WHERE u.organization_id = %s ORDER BY u.created_at, u.id""",
            (*params, user.org_id),
        )
    return [
        {"id": r["id"], "orgId": r["organization_id"], "name": r["name"], "email": r["email"], "role": r["role"],
         "team": r["team"], "active": r["active"], "ownedItems": int(r["owned"])}
        for r in rows
    ]


@router.post("/users", status_code=201)
def add_user(body: dict = Body(default={}), user: User = Depends(current_user)):
    require_role(user, ["Admin"], "add people")
    name, email, password = _account_fields(body)
    wait = login_guard.adding_people_paused(user.org_id)
    if wait:
        return _too_many("failed", wait)
    with tx() as conn:
        if one(conn, "SELECT 1 AS x FROM users WHERE lower(email) = %s", (email,)):
            # An Admin has to be told, but a workspace must not become a tool for testing many addresses.
            login_guard.register_taken_email(user.org_id)
            raise HttpError(409, "An account with this email already exists.")
        role = body.get("role") if body.get("role") in ROLES else "Employee"
        team = js_str(body.get("team")).strip() or "General"
        uid = new_id("u")
        _insert_user(conn, uid, user.org_id, name, email, role, team, hash_password(password))
        audit(conn, user.org_id, user.id, "Teammate added", f"{name} joined as {role}", "violet")
    return {"id": uid, "name": name, "email": email, "role": role, "team": team}


def _admin_count(conn, org_id: str) -> int:
    return one(conn, "SELECT count(*) AS n FROM users WHERE organization_id = %s AND role = 'Admin' AND disabled_at IS NULL", (org_id,))["n"]


@router.patch("/users/{target_id}")
def update_user(target_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    """Changes the role, name or team, or deactivates and reactivates somebody ({"active": false})."""
    require_role(user, ["Admin"], "change roles")
    with tx() as conn:
        conn.execute("SELECT 1 FROM organizations WHERE id = %s FOR UPDATE", (user.org_id,))  # so that two Admins cannot remove each other
        target = one(conn, "SELECT * FROM users WHERE id = %s AND organization_id = %s FOR UPDATE", (target_id, user.org_id))
        if not target:
            raise HttpError(404, "User not found")
        was_active = target["disabled_at"] is None
        role = body["role"] if "role" in body or not {"name", "team", "active"} & body.keys() else target["role"]
        active = body.get("active", was_active)
        name = js_str(body["name"]).strip() if "name" in body else target["name"]
        team = js_str(body["team"]).strip()[:80] or "General" if "team" in body else target["team"]
        if role not in ROLES:
            raise HttpError(422, "Unknown role.")
        if not isinstance(active, bool):
            raise HttpError(422, "active must be true or false.")
        if "name" in body:
            check_name(name)
        if target_id == user.id and not active:
            raise HttpError(422, "You cannot deactivate yourself.")
        if target["role"] == "Admin" and was_active and (role != "Admin" or not active) and _admin_count(conn, user.org_id) <= 1:
            raise HttpError(422, "The organization needs at least one Admin.")
        conn.execute(
            """UPDATE users SET role = %s, name = %s, team = %s,
                 disabled_at = CASE WHEN %s THEN NULL ELSE coalesce(disabled_at, now()) END WHERE id = %s""",
            (role, name, team, active, target_id),
        )
        if not active and was_active:
            conn.execute("DELETE FROM password_links WHERE user_id = %s", (target_id,))
            audit(conn, user.org_id, user.id, "Person deactivated", f"{name} can no longer sign in. Their knowledge stays", "critical")
        if active and not was_active:
            audit(conn, user.org_id, user.id, "Person reactivated", f"{name} can sign in again", "violet")
        if role != target["role"]:
            audit(conn, user.org_id, user.id, "Role changed", f"{name} is now {role}", "violet")
        if (name, team) != (target["name"], target["team"]):
            audit(conn, user.org_id, user.id, "Profile changed", f"{target['name']} is now {name}, {team}", "info")
    return {**_public({**target, "role": role, "name": name, "team": team}), "active": active}


@router.delete("/users/{target_id}")
def remove_user(target_id: str, user: User = Depends(current_user)):
    require_role(user, ["Admin"], "remove people")
    if target_id == user.id:
        raise HttpError(422, "You cannot remove yourself.")
    with tx() as conn:
        target = one(conn, "SELECT * FROM users WHERE id = %s AND organization_id = %s FOR UPDATE", (target_id, user.org_id))
        if not target:
            raise HttpError(404, "User not found")
        if target["role"] == "Admin" and target["disabled_at"] is None and _admin_count(conn, user.org_id) <= 1:
            raise HttpError(422, "The organization needs at least one Admin.")
        conn.execute("DELETE FROM users WHERE id = %s", (target_id,))
        audit(conn, user.org_id, user.id, "Person removed", f"{target['name']} was removed from the workspace", "critical")
    return {"ok": True}


@router.post("/admin/reset", status_code=201)
def admin_reset(user: User = Depends(current_user)):
    from ..seed import DEMO_ORG_IDS, reset_demo

    require_role(user, ["Admin"], "reset the demo data")
    if user.org_id not in DEMO_ORG_IDS:
        raise HttpError(403, "Only the demo organizations can be reset.")
    with tx() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(424243)")
        reset_demo(conn)
    return {"ok": True}


@router.get("/healthz")
def healthz():
    with tx() as conn:
        ext = one(conn, "SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        orgs = one(conn, "SELECT count(*) AS n FROM organizations")["n"]
    return {
        "status": "healthy",
        "timestamp": now().isoformat().replace("+00:00", "Z"),
        "storage": "postgresql",
        "database": f"pgvector {ext['extversion'] if ext else 'unavailable'}",
        "providers": {
            "interview": (f"{ai_provider.configured()} + bb-rules-engine v1.0 fallback" if ai_provider.configured() else "bb-rules-engine v1.0 (no LLM key set)"),
            "retrieval": "bb-hybrid v2 (lexical + pgvector, permission-aware)",
            "embeddings": embeddings.MODEL,
        },
        "counts": {"orgs": orgs},
    }
