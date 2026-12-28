"""Explainable knowledge-loss risk per area."""
from __future__ import annotations

import math
import re

import psycopg
from fastapi import APIRouter, Depends

from ..common import REVIEWERS, User, current_user, now, visibility_sql
from ..db import all_, read
from ..disclosure import plans_for

router = APIRouter(prefix="/api")

DAY_S = 86_400


def js_round(x: float) -> int:
    """JavaScript Math.round (half rounds up)."""
    return int(math.floor(x + 0.5))


def compute_risks(conn: psycopg.Connection, user: User) -> list[dict]:
    """Risk per area, worked out from the items this person may see (see the policy in disclosure.py)."""
    where, params = visibility_sql(user, "k")
    items = all_(
        conn,
        f"""SELECT k.id, k.area, k.owner_id, k.status, k.coverage, k.gaps, k.verified_at, k.updated_at, k.review_date FROM knowledge_items k
           WHERE {where} AND k.status NOT IN ('Archived','Rejected') ORDER BY k.created_at, k.id""",
        params,
    )
    transfers = all_(
        conn,
        "SELECT id, title, area, status, successor_id FROM transfer_plans WHERE organization_id = %s ORDER BY created_at, id",
        (user.org_id,),
    )
    people = all_(conn, "SELECT id, name, disabled_at FROM users WHERE organization_id = %s", (user.org_id,))
    names = {r["id"]: r["name"] for r in people}
    active_ids = {r["id"] for r in people if r["disabled_at"] is None}
    name_of = lambda uid: names.get(uid, "Unassigned") if uid else "Unassigned"  # noqa: E731
    t_now = now()
    open_plans: dict[str, dict] = {}  # the first of each area
    for t in transfers:
        if t["status"] != "Verified":
            open_plans.setdefault(t["area"], t)
    plan_status = {i: status for i, (_, status) in plans_for(conn, user, list(open_plans.values())).items()}

    areas: list[str] = []
    for k in items:
        if k["area"] not in areas:
            areas.append(k["area"])

    out = []
    for area in areas:
        in_area = [k for k in items if k["area"] == area]
        by_owner: dict = {}
        for k in in_area:
            by_owner[k["owner_id"]] = by_owner.get(k["owner_id"], 0) + 1
        top_owner, top_count = sorted(by_owner.items(), key=lambda e: -e[1])[0]
        verified_successors = [t["successor_id"] for t in transfers if t["area"] == area and t["status"] == "Verified"]
        active = open_plans.get(area)
        # Somebody who has left, or been removed, is not there to ask any more.
        experts = [uid for uid in dict.fromkeys([*by_owner, *verified_successors]) if uid in active_ids]

        n = len(in_area)
        expertise = js_round(top_count / n * 100)
        documentation = js_round(100 - sum(k["coverage"] for k in in_area) / n)
        fresh_sum = 0.0
        for k in in_area:
            if k["status"] == "Outdated":
                fresh_sum += 100
            else:
                ref = k["verified_at"] or k["updated_at"]
                fresh_sum += min(100, (t_now - ref).total_seconds() / DAY_S / 90 * 100)
        freshness = js_round(fresh_sum / n)
        backup = 100 if len(experts) <= 1 else 45 if len(experts) == 2 else 15
        if active and len(experts) <= 1:
            backup -= 20

        score = js_round(expertise * 0.3 + documentation * 0.2 + freshness * 0.2 + backup * 0.3)
        level = "Critical" if score >= 70 else "High" if score >= 55 else "Medium" if score >= 35 else "Low"
        owner_name = name_of(top_owner)

        reasons: list[str] = []
        if expertise >= 60:
            reasons.append(f"{owner_name} owns {top_count} of {n} items ({expertise}%) in this area.")
        if top_owner in names and top_owner not in active_ids:
            reasons.append(f"{owner_name} is no longer active, so nobody can be asked about these items.")
        if len(experts) <= 1:
            reasons.append("No second expert or verified successor exists.")
        if active:
            reasons.append(f"Transfer \"{active['title']}\" is {plan_status[active["id"]].lower()} — risk drops when it is verified.")
        if documentation >= 30:
            reasons.append(f"Average documentation coverage is only {100 - documentation}%.")
        stale = [
            k for k in in_area
            if k["status"] == "Outdated" or (k["status"] == "Verified" and k["review_date"] and k["review_date"] < t_now)
            or (k["verified_at"] and (t_now - k["verified_at"]).total_seconds() > 60 * DAY_S)
        ]
        if stale:
            reasons.append(f"{len(stale)} item(s) are outdated or not re-verified in 60+ days.")
        gaps = sum(len(k["gaps"] or []) for k in in_area)
        if gaps:
            reasons.append(f"{gaps} open knowledge gap(s) were detected in interviews.")
        if not reasons:
            reasons.append("Knowledge is spread across experts, documented and fresh.")

        suffix = "is resilient" if level == "Low" else "knowledge concentration" if expertise >= 60 else "continuity gaps"
        out.append({
            "id": "risk-" + re.sub(r"[^a-z0-9]+", "-", area.lower()),
            "title": f"{area} {suffix}",
            "owner": owner_name,
            "ownerId": top_owner,
            "level": level,
            "score": score,
            "area": area,
            "summary": reasons[0],
            "factors": {"expertise": expertise, "documentation": documentation, "freshness": freshness, "backup": max(0, backup)},
            "reasons": reasons,
            "itemCount": n,
            "experts": [name_of(e) for e in experts],
        })
    out.sort(key=lambda r: -r["score"])
    return out


def risks_for(conn: psycopg.Connection, user: User, found: list[dict] | None = None) -> list[dict]:
    """The areas whose risk this person may look at: Reviewers, Managers, HR and Admins all of them, everybody else the
    areas in which they own knowledge or are part of a transfer. `found` is compute_risks(conn, user) if it is there already."""
    found = compute_risks(conn, user) if found is None else found
    if user.role in REVIEWERS or user.role == "HR":
        return found
    where, params = visibility_sql(user, "k")
    own = {
        r["area"] for r in all_(
            conn,
            f"""SELECT k.area FROM knowledge_items k WHERE {where} AND k.owner_id = %s
                UNION SELECT area FROM transfer_plans WHERE organization_id = %s AND %s IN (owner_id, successor_id)""",
            (*params, user.id, user.org_id, user.id),
        )
    }
    return [r for r in found if r["area"] in own]


@router.get("/risks")
def risks(user: User = Depends(current_user)):
    with read() as conn:
        return risks_for(conn, user)
