"""Dashboard summary, onboarding checklist and activity feed."""
from __future__ import annotations

import itertools
from datetime import timedelta

import psycopg
from fastapi import APIRouter, Depends

from ..common import REVIEWERS, User, current_user, document_visibility_sql, fmt_date, name_of, now, relative, visibility_sql
from ..db import all_, one, read
from ..disclosure import events_for, plans_for, visible_items
from .risk import compute_risks, js_round, risks_for

router = APIRouter(prefix="/api")


def onboarding(conn: psycopg.Connection, user: User) -> dict:
    o = user.org_id
    k_where, k_params = visibility_sql(user, "k")
    d_where, d_params = document_visibility_sql(user, "d")
    people = all_(conn, "SELECT id, role FROM users WHERE organization_id = %s", (o,))
    done = one(
        conn,
        f"""SELECT
              EXISTS (SELECT 1 FROM interviews i JOIN knowledge_items k ON k.id = i.knowledge_id WHERE {k_where} AND i.status = 'Completed') AS interview,
              EXISTS (SELECT 1 FROM knowledge_items k WHERE {k_where} AND k.status = 'Verified') AS verify,
              EXISTS (SELECT 1 FROM document_links l JOIN documents d ON d.id = l.document_id WHERE {d_where}) AS evidence,
              EXISTS (SELECT 1 FROM transfer_plans WHERE organization_id = %s) AS transfer,
              EXISTS (SELECT 1 FROM audit_events WHERE organization_id = %s AND action = 'Assistant query') AS ask""",
        (*k_params, *k_params, *d_params, o, o),
    )
    steps = [
        {"key": "reviewer", "title": "Add a reviewer", "detail": "Someone other than the expert must verify knowledge.", "href": "/admin",
         "done": any(u["role"] in ("Reviewer", "Manager") or (u["role"] == "Admin" and u["id"] != user.id) for u in people)},
        {"key": "successor", "title": "Add a successor", "detail": "The person who will take over the knowledge.", "href": "/admin",
         "done": any(u["role"] == "Successor" for u in people)},
        {"key": "interview", "title": "Capture knowledge in an interview", "detail": "Text or voice. A handover document is generated at the end.", "href": "/interview",
         "done": done["interview"]},
        {"key": "verify", "title": "Verify a knowledge item", "detail": "A reviewer approves it in the review queue.", "href": "/review", "done": done["verify"]},
        {"key": "evidence", "title": "Upload supporting evidence", "detail": "Link a document to a knowledge item.", "href": "/documents", "done": done["evidence"]},
        {"key": "transfer", "title": "Plan a transfer", "detail": "Assign a successor and a task sequence.", "href": "/transfers", "done": done["transfer"]},
        {"key": "ask", "title": "Ask the assistant", "detail": "Get a cited answer from verified knowledge.", "href": "/assistant", "done": done["ask"]},
    ]
    completed = sum(1 for s in steps if s["done"])
    return {"steps": steps, "completed": completed, "total": len(steps), "done": completed == len(steps)}


@router.get("/dashboard/summary")
def summary(user: User = Depends(current_user)):
    with read() as conn:
        where, params = visibility_sql(user, "k")
        items = all_(conn, f"SELECT k.area, k.status, k.verified_at FROM knowledge_items k WHERE {where} AND k.status NOT IN ('Archived','Rejected')", params)
        risks = compute_risks(conn, user)
        verified = sum(1 for k in items if k["status"] == "Verified")
        avg_risk = sum(r["score"] for r in risks) / len(risks) if risks else 0
        cutoff = now() - timedelta(days=30)
        recent = sum(1 for k in items if k["verified_at"] and k["verified_at"] > cutoff)
        active = one(conn, "SELECT count(*) AS n FROM transfer_plans WHERE organization_id = %s AND status <> 'Verified'", (user.org_id,))["n"]
        return {
            "areas": len({k["area"] for k in items}),
            "items": len(items),
            "verified": verified,
            "criticalRisks": sum(1 for r in risks_for(conn, user, risks) if r["level"] == "Critical"),
            "activeTransfers": int(active),
            "healthScore": js_round(verified / max(1, len(items)) * 50 + (100 - avg_risk) * 0.5),
            "healthDelta": recent,
            "reviewCount": sum(1 for k in items if k["status"] == "Review"),
            "onboarding": onboarding(conn, user),
        }


@router.get("/tasks")
def my_tasks(user: User = Depends(current_user)):
    """What is waiting for this person, most pressing first. Worked out from the records, so it is never out of date."""
    todo: list[dict] = []
    with read() as conn:
        for i in all_(conn, "SELECT * FROM interviews WHERE user_id = %s AND requested_by IS NOT NULL AND status = 'In Progress' ORDER BY created_at", (user.id,)):
            todo.append({"kind": "interview", "title": f"Interview about {i['topic']}", "detail": f"{name_of(conn, i['requested_by'])} asked for it.",
                         "href": f"/interview?resume={i['id']}"})
        for k in all_(
            conn,
            """SELECT id, title, status, review_note, review_date FROM knowledge_items WHERE organization_id = %s AND owner_id = %s
               AND (status = 'Outdated' OR (status = 'Draft' AND review_note IS NOT NULL) OR (status = 'Verified' AND review_date < now()))
               ORDER BY updated_at""",
            (user.org_id, user.id),
        ):
            detail = {"Outdated": "Marked as outdated. Update it and submit it again.", "Draft": f"Changes were requested: {k['review_note']}"}.get(
                k["status"], f"The review was due on {fmt_date(k['review_date'])}. Check that it is still right.")
            todo.append({"kind": "knowledge", "title": k["title"], "detail": detail, "href": f"/knowledge/{k['id']}"})
        plans = all_(conn, "SELECT * FROM transfer_plans WHERE organization_id = %s AND status <> 'Verified' ORDER BY due", (user.org_id,))
        shown = plans_for(conn, user, plans)
        for t in plans:
            tasks, status = shown[t["id"]]
            waiting = sum(1 for x in tasks if x["status"] != "Completed")
            if t["successor_id"] == user.id and waiting:
                todo.append({"kind": "transfer", "title": t["title"], "detail": f"{waiting} transfer task{'' if waiting == 1 else 's'} left, due {fmt_date(t['due'])}.",
                             "href": "/transfers"})
            elif user.role in REVIEWERS and status == "Ready for verification" and t["successor_id"] != user.id:
                todo.append({"kind": "transfer", "title": t["title"], "detail": f"{name_of(conn, t['successor_id'])} is ready to be verified.", "href": "/transfers"})
        if user.role in REVIEWERS:
            n = one(
                conn,
                """SELECT count(*) FILTER (WHERE status = 'Review') AS review, count(*) FILTER (WHERE status = 'Verified' AND review_date < now()) AS overdue
                   FROM knowledge_items WHERE organization_id = %s AND owner_id IS DISTINCT FROM %s""",
                (user.org_id, user.id),
            )
            for count, what in ((n["review"], "waiting for review"), (n["overdue"], "due to be checked again")):
                if count:
                    todo.append({"kind": "review", "title": f"{count} knowledge item{'' if count == 1 else 's'} {what}", "detail": "Open the review queue.", "href": "/review"})
    return todo


@router.get("/activity")
def activity(limit: int = 15, user: User = Depends(current_user)):
    """The latest events this person may know about. Reads on past hidden ones, because a shorter list would show them."""
    limit = min(max(limit, 1), 200)
    batch = max(100, limit)
    shown: list[dict] = []
    with read() as conn:
        for start in itertools.count(0, batch):
            rows = all_(
                conn,
                """SELECT id, action, detail, template, refs, tone, created_at FROM audit_events
                   WHERE organization_id = %s ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
                (user.org_id, batch, start),
            )
            texts = events_for(conn, user, rows)
            open_to = visible_items(conn, user, {r["id"] for a in rows for r in a["refs"] or [] if r["kind"] == "knowledge"})
            shown += [
                {"id": a["id"], "title": a["action"], "detail": detail, "time": relative(a["created_at"]), "tone": a["tone"],
                 "href": next((f"/knowledge/{r['id']}" for r in a["refs"] or [] if r["kind"] == "knowledge" and r["id"] in open_to), None)}
                for a, detail in zip(rows, texts) if detail is not None
            ]
            if len(shown) >= limit or len(rows) < batch:
                return shown[:limit]
