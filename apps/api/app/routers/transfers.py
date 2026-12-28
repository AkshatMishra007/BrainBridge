"""Successor transfer plans: port of list/create/updateTask/verify."""
from __future__ import annotations

from datetime import timedelta

import psycopg
from fastapi import APIRouter, Body, Depends

from ..common import PLANNERS, REVIEWERS, HttpError, User, audit, current_user, fmt_date, name_of, new_id, now, require_role, visibility_sql
from ..db import all_, one, read, tx
from ..disclosure import hidden_from, item_behind, item_ref, plans_for, status_from, tasks_for
from .auth import js_str
from .risk import compute_risks, js_round

router = APIRouter(prefix="/api")

TASK_STATUSES = ["Pending", "In Progress", "Completed"]


def serialize(conn: psycopg.Connection, user: User, t: dict) -> dict:
    return serialize_plans(conn, user, [t])[0]


def serialize_plans(conn: psycopg.Connection, user: User, plans: list[dict]) -> list[dict]:
    shown, theirs = plans_for(conn, user, plans), {}
    for t in plans:
        theirs.setdefault(t["successor_id"], []).extend(shown[t["id"]][0])
    unseen = hidden_from(conn, theirs) if plans else set()
    return [_serialize(conn, t, *shown[t["id"]], unseen) for t in plans]


def _serialize(conn: psycopg.Connection, t: dict, rows: list[dict], status: str, unseen: set[str]) -> dict:
    tasks = [
        {"id": r["id"], "title": r["title"], "status": r["status"],
         **({"evidence": r["evidence"]} if r["evidence"] is not None else {}),
         **({"hiddenFromSuccessor": True} if r["id"] in unseen else {})}
        for r in rows
    ]
    done = sum(1 for x in tasks if x["status"] == "Completed")
    return {
        "id": t["id"],
        "title": t["title"],
        "area": t["area"],
        "owner": name_of(conn, t["owner_id"]),
        "ownerId": t["owner_id"],
        "successor": name_of(conn, t["successor_id"]),
        "successorId": t["successor_id"],
        "status": status,
        "progress": js_round(done / len(tasks) * 100) if tasks else 0,
        "due": fmt_date(t["due"]),
        "taskCount": len(tasks),
        "completedTasks": done,
        "tasks": tasks,
        "readinessNote": t["readiness_note"],
        "verifiedBy": name_of(conn, t["verified_by"]) if t["verified_by"] else None,
    }


def _pick(items: list[dict], limit: int) -> list[dict]:
    """The first items of an area. Restricted ones are counted apart: if they used up places, colleagues who may not see
    them would notice that ordinary items are missing."""
    left = {True: limit, False: limit}
    picked = []
    for k in items:
        restricted = k["confidentiality"] == "Restricted"
        if left[restricted]:
            left[restricted] -= 1
            picked.append(k)
    return picked


def _due(days):
    try:
        days = 30 if days is None else float(days)
        if not -3650 <= days <= 3650:  # also refuses "not a number"
            raise ValueError
    except (TypeError, ValueError):
        raise HttpError(422, "dueDays must be a number.") from None
    return now() + timedelta(days=days)


def _refresh_status(conn, plan: dict) -> str:
    """The saved status covers all tasks. It changes whenever a task does."""
    status = status_from(all_(conn, "SELECT status FROM transfer_tasks WHERE transfer_plan_id = %s", (plan["id"],)))
    conn.execute("UPDATE transfer_plans SET status = %s WHERE id = %s", (status, plan["id"]))
    return status


def _open_plan(conn, user: User, transfer_id: str) -> dict:
    t = _find(conn, user, transfer_id)
    if t["status"] == "Verified":
        raise HttpError(409, "Transfer is already verified.")
    return t


def _find(conn, user: User, transfer_id: str) -> dict:
    t = one(conn, "SELECT * FROM transfer_plans WHERE id = %s AND organization_id = %s FOR UPDATE", (transfer_id, user.org_id))
    if not t:
        raise HttpError(404, "Transfer not found")
    return t


@router.get("/transfers")
def list_transfers(user: User = Depends(current_user)):
    with read() as conn:
        rows = all_(conn, "SELECT * FROM transfer_plans WHERE organization_id = %s ORDER BY created_at DESC", (user.org_id,))
        return serialize_plans(conn, user, rows)


@router.post("/transfers", status_code=201)
def create_transfer(body: dict = Body(default={}), user: User = Depends(current_user)):
    require_role(user, PLANNERS, "create transfer plans")
    with tx() as conn:
        org_users = all_(
            conn, "SELECT id, name FROM users WHERE organization_id = %s AND disabled_at IS NULL ORDER BY created_at, id", (user.org_id,)
        )
        successor = next((u for u in org_users if u["id"] == body.get("successorId")), None) or next(
            (u for u in org_users if u["name"].lower() == js_str(body.get("successor")).strip().lower()), None
        )
        if not successor:
            raise HttpError(422, "Successor must be an active user in your organization.")
        owner = next((u for u in org_users if u["id"] == body.get("ownerId")), None)
        area = body.get("area") or None
        if not area and owner:
            where, params = visibility_sql(user, "k")
            row = one(
                conn, f"SELECT k.area FROM knowledge_items k WHERE k.owner_id = %s AND {where} ORDER BY k.created_at, k.id LIMIT 1",
                (owner["id"], *params),
            )
            area = row["area"] if row else None
        area = js_str(area) if area else "General"
        if owner:
            owner_id = owner["id"]
        else:
            risk = next((r for r in compute_risks(conn, user) if r["area"] == area), None)
            owner_id = (risk and risk["ownerId"]) or user.id
        if owner_id == successor["id"]:
            raise HttpError(422, "Owner and successor must be different people.")
        title = js_str(body.get("title")).strip() or f"{area} continuity"

        area_items = all_(
            conn,
            """SELECT id, title, gaps, confidentiality FROM knowledge_items WHERE organization_id = %s AND area = %s AND status <> 'Rejected'
               ORDER BY created_at, id""",
            (user.org_id, area),
        )
        # Each task that quotes an item keeps its ID. Who may read the title is decided when the task is shown.
        tasks = [(f"Kick-off: {name_of(conn, owner_id)} walks {successor['name']} through {area}", None)]
        tasks += [(f'Study and explain "{k["title"]}"', k["id"]) for k in _pick(area_items, 4)]
        tasks += [(f"Close gap: {k['gaps'][0]}", k["id"]) for k in _pick([k for k in area_items if k["gaps"]], 2)]
        tasks.append((f"{successor['name']} runs a supervised dry-run with evidence", None))

        due = _due(body.get("dueDays"))
        tid = new_id("t")
        conn.execute(
            """INSERT INTO transfer_plans (id, organization_id, title, area, owner_id, successor_id, status, due, created_at)
               VALUES (%s,%s,%s,%s,%s,%s,'Planned',%s,%s)""",
            (tid, user.org_id, title, area, owner_id, successor["id"], due, now()),
        )
        for pos, (task_title, item_id) in enumerate(tasks):
            conn.execute(
                "INSERT INTO transfer_tasks (id, transfer_plan_id, position, title, status, knowledge_item_id) VALUES (%s,%s,%s,%s,'Pending',%s)",
                (new_id("tt"), tid, pos, task_title, item_id),
            )
        audit(conn, user.org_id, user.id, "Transfer planned", f"{successor['name']} assigned as successor for {area}", "violet")
        return serialize(conn, user, one(conn, "SELECT * FROM transfer_plans WHERE id = %s", (tid,)))


@router.patch("/transfers/{transfer_id}")
def update_transfer(transfer_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    """Changes the title, the due date, the owner or the successor of a plan that is not verified yet."""
    require_role(user, PLANNERS, "change transfer plans")
    with tx() as conn:
        t = _open_plan(conn, user, transfer_id)
        n = dict(t)
        if body.get("title") is not None:
            n["title"] = js_str(body["title"]).strip()[:200] or t["title"]
        if body.get("dueDays") is not None:
            n["due"] = _due(body["dueDays"])
        for key, column in (("ownerId", "owner_id"), ("successorId", "successor_id")):
            if body.get(key) is not None and body[key] != t[column]:
                if not one(conn, "SELECT 1 AS x FROM users WHERE id = %s AND organization_id = %s AND disabled_at IS NULL", (js_str(body[key]), user.org_id)):
                    raise HttpError(422, "Owner and successor must be active people in your organization.")
                n[column] = js_str(body[key])
        if n["owner_id"] == n["successor_id"] and n["owner_id"]:
            raise HttpError(422, "Owner and successor must be different people.")
        conn.execute(
            "UPDATE transfer_plans SET title = %s, due = %s, owner_id = %s, successor_id = %s WHERE id = %s",
            (n["title"], n["due"], n["owner_id"], n["successor_id"], t["id"]),
        )
        changes = [f"{what} is now {name_of(conn, n[c])}" for what, c in (("the owner", "owner_id"), ("the successor", "successor_id")) if n[c] != t[c]]
        audit(conn, user.org_id, user.id, "Transfer changed", f"{user.name} changed {n['title']}{': ' if changes else ''}{', '.join(changes)}", "violet")
        return serialize(conn, user, n)


@router.delete("/transfers/{transfer_id}")
def cancel_transfer(transfer_id: str, user: User = Depends(current_user)):
    """A verified plan is a record of who was found ready, so it stays."""
    require_role(user, PLANNERS, "cancel transfer plans")
    with tx() as conn:
        t = _open_plan(conn, user, transfer_id)
        conn.execute("DELETE FROM transfer_plans WHERE id = %s", (t["id"],))
        audit(conn, user.org_id, user.id, "Transfer cancelled", f"{user.name} cancelled {t['title']}", "critical")
    return {"ok": True}


@router.post("/transfers/{transfer_id}/tasks", status_code=201)
def add_task(transfer_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    """Adds a task in words of one's own, or one about a knowledge item ({"knowledgeId": ...})."""
    title = js_str(body.get("title")).strip()[:300]
    with tx() as conn:
        t = _open_plan(conn, user, transfer_id)
        if user.id != t["owner_id"]:
            require_role(user, PLANNERS, "add tasks to this transfer")
        item_id = None
        if body.get("knowledgeId"):
            where, params = visibility_sql(user, "k")
            k = one(conn, f"SELECT k.id, k.title FROM knowledge_items k WHERE k.id = %s AND {where}", (js_str(body["knowledgeId"]), *params))
            if not k:
                raise HttpError(404, "Knowledge item not found")
            item_id, title = k["id"], title or f'Study and explain "{k["title"]}"'
        if len(title) < 3:
            raise HttpError(422, "Describe the task.")
        if item_id is None and item_behind({"knowledge_item_id": None, "title": title}):
            title = f"Task: {title}"  # that wording is kept for tasks about an item, which not everybody may see
        conn.execute(
            """INSERT INTO transfer_tasks (id, transfer_plan_id, position, title, status, knowledge_item_id)
               VALUES (%s, %s, (SELECT COALESCE(MAX(position), -1) + 1 FROM transfer_tasks WHERE transfer_plan_id = %s), %s, 'Pending', %s)""",
            (new_id("tt"), t["id"], t["id"], title, item_id),
        )
        return serialize(conn, user, {**t, "status": _refresh_status(conn, t)})


@router.delete("/transfers/{transfer_id}/tasks/{task_id}")
def remove_task(transfer_id: str, task_id: str, user: User = Depends(current_user)):
    with tx() as conn:
        t = _open_plan(conn, user, transfer_id)
        if user.id != t["owner_id"]:
            require_role(user, PLANNERS, "remove tasks from this transfer")
        shown = tasks_for(conn, user, all_(conn, "SELECT * FROM transfer_tasks WHERE transfer_plan_id = %s", (t["id"],)))
        task = next((x for x in shown if x["id"] == task_id), None)
        if not task:
            raise HttpError(404, "Task not found")
        if len(shown) == 1:  # counted from what this person sees, so that it says nothing about hidden tasks
            raise HttpError(409, "A plan needs at least one task.")
        conn.execute("DELETE FROM transfer_tasks WHERE id = %s", (task["id"],))
        return serialize(conn, user, {**t, "status": _refresh_status(conn, t)})


@router.patch("/transfers/{transfer_id}/tasks/{task_id}")
def update_task(transfer_id: str, task_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    status = body.get("status")
    evidence = body.get("evidence")
    with tx() as conn:
        t = _find(conn, user, transfer_id)
        if user.id not in (t["successor_id"], t["owner_id"]):
            require_role(user, PLANNERS, "update tasks on this transfer")
        if t["status"] == "Verified":
            raise HttpError(409, "Transfer is already verified.")
        task = one(conn, "SELECT * FROM transfer_tasks WHERE id = %s AND transfer_plan_id = %s", (task_id, transfer_id))
        if not task or not tasks_for(conn, user, [task]):
            raise HttpError(404, "Task not found")
        if status not in TASK_STATUSES:
            raise HttpError(400, "Invalid status")
        if evidence:
            conn.execute("UPDATE transfer_tasks SET status = %s, evidence = %s WHERE id = %s", (status, js_str(evidence), task_id))
        else:
            conn.execute("UPDATE transfer_tasks SET status = %s WHERE id = %s", (status, task_id))
        new_status = _refresh_status(conn, t)
        if status == "Completed" and item_behind(task):
            audit(conn, user.org_id, user.id, "Transfer task completed", f"{user.name}: {{0}}", "info",
                  [item_ref({"id": item_behind(task)}, task["title"], hidden="a task about a restricted item")])
        elif status == "Completed":
            audit(conn, user.org_id, user.id, "Transfer task completed", f"{user.name}: {task['title']}", "info")
        return serialize(conn, user, {**t, "status": new_status})


@router.post("/transfers/{transfer_id}/verify", status_code=201)
def verify_transfer(transfer_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    require_role(user, REVIEWERS, "verify successor readiness")
    note = js_str(body.get("note")).strip()
    with tx() as conn:
        t = _find(conn, user, transfer_id)
        # Compared with the saved record, never with the request, and it applies to every role.
        if t["successor_id"] == user.id:
            raise HttpError(403, "You cannot verify your own readiness. Another Reviewer, Manager or Admin must do it.")
        if not t["successor_id"]:
            raise HttpError(409, "This transfer no longer has a successor to verify.")
        if t["status"] == "Verified":
            raise HttpError(409, "Transfer is already verified.")
        if one(conn, "SELECT 1 AS x FROM transfer_tasks WHERE transfer_plan_id = %s AND status <> 'Completed' LIMIT 1", (transfer_id,)):
            raise HttpError(409, "All tasks must be completed before readiness can be verified.")
        if not note:
            raise HttpError(422, "Describe the evidence of readiness.")
        conn.execute(
            "UPDATE transfer_plans SET status = 'Verified', readiness_note = %s, verified_by = %s WHERE id = %s",
            (note, user.id, transfer_id),
        )
        audit(conn, user.org_id, user.id, "Successor verified",
              f"{name_of(conn, t['successor_id'])} is verified ready for {t['area']}. Approved by {user.name}", "success")
        return serialize(conn, user, {**t, "status": "Verified", "readiness_note": note, "verified_by": user.id})
