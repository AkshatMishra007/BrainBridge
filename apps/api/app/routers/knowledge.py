"""Knowledge items: list, create, edit and the review lifecycle."""
from __future__ import annotations

from typing import Any

import psycopg
from fastapi import APIRouter, Body, Depends, Response

from ..common import (
    DAY, REVIEWERS, HttpError, User, audit, can_see_restricted, current_user, document_visibility_sql, fmt_date, name_of,
    new_id, now, org_settings, relative, require_role, visibility_sql,
)
from ..db import all_, by, jsonb, one, read, tx
from ..disclosure import item_ref
from ..embeddings import reindex_item

router = APIRouter(prefix="/api")

TYPES = ["Workflow", "Decision", "Troubleshooting", "Exception", "Lesson", "SOP", "FAQ"]
MAX_ENTRIES = 50
MAX_PAGE = 200


def is_overdue(k: dict) -> bool:
    """Verified, but the date for checking it again has passed. Worked out when it is shown, so it needs no scheduled job."""
    return k["status"] == "Verified" and k["review_date"] is not None and k["review_date"] < now()


def serialize_knowledge(conn: psycopg.Connection, user: User, k: dict) -> dict[str, Any]:
    return serialize_items(conn, user, [k])[0]


def serialize_items(conn: psycopg.Connection, user: User, items: list[dict]) -> list[dict[str, Any]]:
    """Asks for the documents and versions of all items at once, so a long list needs no more queries than a short one."""
    if not items:
        return []
    ids = [k["id"] for k in items]
    where, params = document_visibility_sql(user, "d")  # a file may also support a Restricted item
    docs = by(all_(
        conn,
        f"""SELECT l.knowledge_item_id, d.id, d.name, d.type, d.status FROM document_links l JOIN documents d ON d.id = l.document_id
           WHERE l.knowledge_item_id = ANY(%s) AND {where} ORDER BY l.created_at""",
        (ids, *params),
    ), "knowledge_item_id")
    versions = by(all_(
        conn,
        "SELECT knowledge_item_id, version, edited_by, created_at FROM knowledge_versions WHERE knowledge_item_id = ANY(%s) ORDER BY version",
        (ids,),
    ), "knowledge_item_id")
    return [_serialize(conn, k, docs.get(k["id"], []), versions.get(k["id"], [])) for k in items]


def _serialize(conn: psycopg.Connection, k: dict, docs: list[dict], versions: list[dict]) -> dict[str, Any]:
    return {
        "id": k["id"],
        "title": k["title"],
        "type": k["type"],
        "area": k["area"],
        "owner": name_of(conn, k["owner_id"]),
        "ownerId": k["owner_id"],
        "authorId": versions[0]["edited_by"] if versions else None,  # like _author
        "status": k["status"],
        "confidentiality": k["confidentiality"],
        "updatedAt": relative(k["updated_at"]),
        "reviewDate": fmt_date(k["review_date"]),
        "reviewOverdue": is_overdue(k),
        "coverage": k["coverage"],
        "description": k["description"],
        "steps": k["steps"],
        "exceptions": k["exceptions"],
        "contacts": k["contacts"],
        "gaps": k["gaps"],
        "source": k["source"],
        "sourceInterviewId": k["source_interview_id"],
        "verifiedAt": fmt_date(k["verified_at"]),
        "verifiedBy": name_of(conn, k["verified_by"]) if k["verified_by"] else None,
        "reviewNote": k["review_note"] or None,
        "documents": [{"id": d["id"], "name": d["name"], "type": d["type"], "status": d["status"]} for d in docs],
        "versions": [{"version": v["version"], "editedBy": name_of(conn, v["edited_by"]), "at": fmt_date(v["created_at"])} for v in versions],
    }


def _load(conn: psycopg.Connection, user: User, item_id: str, lock: bool = False) -> dict:
    sql = "SELECT * FROM knowledge_items WHERE id = %s AND organization_id = %s" + (" FOR UPDATE" if lock else "")
    k = one(conn, sql, (item_id, user.org_id))
    if not k or not can_see_restricted(user, k):
        raise HttpError(404, "Knowledge item not found")
    return k


@router.get("/knowledge")
def list_knowledge(
    response: Response, query: str | None = None, status: str | None = None, area: str | None = None, type: str | None = None,
    owner: str | None = None, overdue: bool = False, limit: int | None = None, offset: int = 0, user: User = Depends(current_user),
):
    """The answer is a plain list. The number of all matches, for paging with limit and offset, is in X-Total-Count."""
    where, params = visibility_sql(user, "k")
    sql = f"FROM knowledge_items k LEFT JOIN users u ON u.id = k.owner_id WHERE {where}"
    args: list[Any] = list(params)
    if status and status != "All":
        sql += " AND k.status = %s"
        args.append(status)
    else:
        sql += " AND k.status NOT IN ('Rejected', 'Archived')"
    for column, value in (("k.area", area), ("k.type", type), ("k.owner_id", user.id if owner == "me" else owner)):
        if value:
            sql += f" AND {column} = %s"
            args.append(value)
    if overdue:
        sql += " AND k.status = 'Verified' AND k.review_date < now()"
    if query:
        sql += (
            " AND strpos(lower(k.title || ' ' || k.area || ' ' || COALESCE(u.name, 'Unassigned') || ' ' || k.description),"
            " lower(%s)) > 0"
        )
        args.append(query)
    with read() as conn:
        response.headers["X-Total-Count"] = str(one(conn, f"SELECT count(*) AS n {sql}", args)["n"])
        page, extra = "", []
        if limit is not None:
            page, extra = " LIMIT %s OFFSET %s", [min(max(limit, 1), MAX_PAGE), min(max(offset, 0), 1_000_000)]
        rows = all_(conn, f"SELECT k.* {sql} ORDER BY k.updated_at DESC, k.id{page}", [*args, *extra])
        return serialize_items(conn, user, rows)


@router.get("/areas")
def list_areas(user: User = Depends(current_user)):
    """The areas in use, for filters and suggestions. Only those of items and documents this person may see."""
    k_where, k_params = visibility_sql(user, "k")
    d_where, d_params = document_visibility_sql(user, "d")
    with read() as conn:
        rows = all_(
            conn,
            f"""SELECT k.area FROM knowledge_items k WHERE {k_where} AND k.status NOT IN ('Rejected', 'Archived')
                UNION SELECT d.area FROM documents d WHERE {d_where} ORDER BY 1""",
            (*k_params, *d_params),
        )
    return [r["area"] for r in rows]


# ------------------------------------------------------------------ writing


def _entries(body: dict, key: str) -> list[str]:
    values = body.get(key) or []
    if not isinstance(values, list):
        raise HttpError(422, f"{key} must be a list.")
    out = [s for s in (str(x).strip() if x is not None else "" for x in values) if s]
    if len(out) > MAX_ENTRIES or any(len(s) > 1000 for s in out):
        raise HttpError(422, f"At most {MAX_ENTRIES} {key} of up to 1000 characters each.")
    return out


def _text(body: dict, key: str, label: str, low: int, high: int) -> str:
    value = str(body[key] if body.get(key) is not None else "").strip()
    if not low <= len(value) <= high:
        raise HttpError(422, f"{label} must be at least {low} characters." if len(value) < low else f"{label} must be at most {high} characters.")
    return value


def _choice(body: dict, key: str, allowed: list[str]) -> str:
    if body[key] not in allowed:
        raise HttpError(422, f"{key} must be one of: {', '.join(allowed)}.")
    return body[key]


def _owner(conn: psycopg.Connection, user: User, owner_id: Any) -> str:
    row = one(conn, "SELECT id FROM users WHERE id = %s AND organization_id = %s AND disabled_at IS NULL", (str(owner_id), user.org_id))
    if not row:
        raise HttpError(422, "The owner must be an active person in your organization.")
    return row["id"]


def _coverage(steps: list, exceptions: list, contacts: list) -> int:
    """For items that were written by hand: a description plus how many of the three other parts are filled in."""
    return 25 * (1 + bool(steps) + bool(exceptions) + bool(contacts))


def _author(conn: psycopg.Connection, item_id: str) -> str | None:
    """Who wrote the item, or gave the interview it comes from."""
    first = one(conn, "SELECT edited_by FROM knowledge_versions WHERE knowledge_item_id = %s ORDER BY version LIMIT 1", (item_id,))
    return first and first["edited_by"]


def _add_version(conn: psycopg.Connection, k: dict, editor: str) -> int:
    ver = one(conn, "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM knowledge_versions WHERE knowledge_item_id = %s", (k["id"],))["v"]
    conn.execute(
        """INSERT INTO knowledge_versions (knowledge_item_id, version, title, description, steps, exceptions, contacts, edited_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (k["id"], ver, k["title"], k["description"], jsonb(k["steps"]), jsonb(k["exceptions"]), jsonb(k["contacts"]), editor),
    )
    return ver


@router.post("/knowledge", status_code=201)
def create_knowledge(body: dict = Body(default={}), user: User = Depends(current_user)):
    """Writes an item by hand, without an interview. It starts as a Draft, or in Review with {"submit": true}."""
    title = _text(body, "title", "Title", 3, 200)
    area = _text(body, "area", "Area", 1, 80)
    description = _text(body, "description", "Description", 20, 5000)
    steps, exceptions, contacts = (_entries(body, key) for key in ("steps", "exceptions", "contacts"))
    kind = _choice(body, "type", TYPES) if body.get("type") else "Workflow"
    confidentiality = _choice(body, "confidentiality", ["Internal", "Restricted"]) if body.get("confidentiality") else "Internal"
    with tx() as conn:
        owner = user.id
        if body.get("ownerId") and body["ownerId"] != user.id:
            require_role(user, REVIEWERS, "create knowledge for somebody else")
            owner = _owner(conn, user, body["ownerId"])
        k = {"id": new_id("k"), "title": title, "description": description, "steps": steps, "exceptions": exceptions, "contacts": contacts}
        conn.execute(
            """INSERT INTO knowledge_items (id, organization_id, title, type, area, owner_id, status, confidentiality, coverage,
                 description, steps, exceptions, contacts, source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'Manual entry')""",
            (k["id"], user.org_id, title, kind, area, owner, "Review" if body.get("submit") is True else "Draft", confidentiality,
             _coverage(steps, exceptions, contacts), description, jsonb(steps), jsonb(exceptions), jsonb(contacts)),
        )
        _add_version(conn, k, user.id)
        audit(conn, user.org_id, user.id, "Knowledge added", f"{user.name} wrote {{0}}", "violet", [item_ref(k)])
        return _fresh(conn, user, k["id"])


@router.get("/knowledge/{item_id}")
def get_knowledge(item_id: str, user: User = Depends(current_user)):
    with read() as conn:
        return serialize_knowledge(conn, user, _load(conn, user, item_id))


@router.get("/knowledge/{item_id}/versions/{version}")
def get_version(item_id: str, version: int, user: User = Depends(current_user)):
    with tx() as conn:
        k = _load(conn, user, item_id)
        v = one(conn, "SELECT * FROM knowledge_versions WHERE knowledge_item_id = %s AND version = %s", (k["id"], min(version, 2_000_000_000)))
        if not v:
            raise HttpError(404, "Version not found")
        return {
            "version": v["version"], "title": v["title"], "description": v["description"], "steps": v["steps"], "exceptions": v["exceptions"],
            "contacts": v["contacts"], "editedBy": name_of(conn, v["edited_by"]), "at": fmt_date(v["created_at"]),
        }


def _set_status(conn: psycopg.Connection, item_id: str, status: str) -> None:
    conn.execute("UPDATE knowledge_items SET status = %s, updated_at = now() WHERE id = %s", (status, item_id))
    reindex_item(conn, item_id)


def _fresh(conn: psycopg.Connection, user: User, item_id: str) -> dict:
    return serialize_knowledge(conn, user, one(conn, "SELECT * FROM knowledge_items WHERE id = %s", (item_id,)))


def _check_restricting(conn: psycopg.Connection, user: User, k: dict, before: str, after: str) -> None:
    """Restricting an item also hides its documents (see document_visibility_sql), so an owner alone cannot do it when a
    document supports somebody else's knowledge as well. Opening a Restricted item again is a Reviewer's decision."""
    if before == after or user.role in REVIEWERS:
        return
    if after == "Internal":
        require_role(user, REVIEWERS, "open a Restricted item to everybody")
    shared = one(
        conn,
        """SELECT 1 AS x FROM document_links mine JOIN documents d ON d.id = mine.document_id
           WHERE mine.knowledge_item_id = %s AND (d.uploaded_by IS DISTINCT FROM %s OR EXISTS (
             SELECT 1 FROM document_links other JOIN knowledge_items o ON o.id = other.knowledge_item_id
             WHERE other.document_id = d.id AND o.owner_id IS DISTINCT FROM %s)) LIMIT 1""",
        (k["id"], user.id, user.id),
    )
    if shared:
        require_role(user, REVIEWERS, "restrict this item, which would also hide documents from colleagues who use them")


def _edit(conn: psycopg.Connection, user: User, k: dict, body: dict) -> dict:
    """Changing the content of a Verified item sends it back to review and adds a version. Changing where it is filed, who
    owns it or who may see it does not."""
    if k["owner_id"] != user.id:
        require_role(user, REVIEWERS, "edit knowledge owned by someone else")
    if body.get("baseVersion") is not None:
        latest = one(conn, "SELECT COALESCE(MAX(version), 0) AS v FROM knowledge_versions WHERE knowledge_item_id = %s", (k["id"],))["v"]
        if body["baseVersion"] != latest:
            raise HttpError(409, "Somebody else changed this item in the meantime. Reload it and make your changes again.")
    n = dict(k)
    # Unchanged values are left alone, so that an older item that is longer than today's limits can still be edited.
    body = {key: value for key, value in body.items() if value != k.get({"ownerId": "owner_id"}.get(key, key))}
    if body.get("title") is not None:
        n["title"] = str(body["title"]).strip()[:200] or k["title"]
    if body.get("description") is not None:
        n["description"] = _text(body, "description", "Description", 20, 5000)
    for key in ("steps", "exceptions", "contacts", "gaps"):
        if isinstance(body.get(key), list):
            n[key] = _entries(body, key)
    if body.get("area") is not None:
        n["area"] = _text(body, "area", "Area", 1, 80)
    if body.get("type") is not None:
        n["type"] = _choice(body, "type", TYPES)
    if body.get("confidentiality") is not None:
        n["confidentiality"] = _choice(body, "confidentiality", ["Internal", "Restricted"])
        _check_restricting(conn, user, k, k["confidentiality"], n["confidentiality"])
    if body.get("ownerId") is not None and body["ownerId"] != k["owner_id"]:
        require_role(user, REVIEWERS, "give knowledge a new owner")
        n["owner_id"] = _owner(conn, user, body["ownerId"])
    content = any(n[key] != k[key] for key in ("title", "description", "steps", "exceptions", "contacts"))
    if content and k["status"] == "Verified":
        n["status"] = "Review"
    if content and k["source"] == "Manual entry":
        n["coverage"] = _coverage(n["steps"], n["exceptions"], n["contacts"])
    conn.execute(
        """UPDATE knowledge_items SET title=%s, type=%s, area=%s, description=%s, steps=%s, exceptions=%s, contacts=%s, gaps=%s,
             status=%s, confidentiality=%s, owner_id=%s, coverage=%s, updated_at=now() WHERE id=%s""",
        (n["title"], n["type"], n["area"], n["description"], jsonb(n["steps"]), jsonb(n["exceptions"]), jsonb(n["contacts"]), jsonb(n["gaps"]),
         n["status"], n["confidentiality"], n["owner_id"], n["coverage"], k["id"]),
    )
    ref = [item_ref(n)]
    if content:
        ver = _add_version(conn, n, user.id)
        audit(conn, user.org_id, user.id, "Knowledge edited", f"{user.name} edited {{0}} (v{ver})", "info", ref)
    elif any(n[key] != k[key] for key in ("type", "area", "gaps")):
        audit(conn, user.org_id, user.id, "Knowledge edited", f"{user.name} updated the details of {{0}}", "info", ref)
    if n["confidentiality"] != k["confidentiality"]:
        audit(conn, user.org_id, user.id, "Access changed", f"{{0}} is now {n['confidentiality']}", "violet", ref)
    if n["owner_id"] != k["owner_id"]:
        audit(conn, user.org_id, user.id, "Owner changed", f"{name_of(conn, n['owner_id'])} now owns {{0}}", "violet", ref)
    reindex_item(conn, k["id"])
    if not can_see_restricted(user, n):  # cannot happen for a Reviewer; an owner never gives an item away
        raise HttpError(403, "This would hide the item from you.")
    return _fresh(conn, user, k["id"])


@router.patch("/knowledge/{item_id}")
def review_knowledge(item_id: str, body: dict = Body(default={}), user: User = Depends(current_user)):
    decision = body.get("decision")
    note = body.get("note")
    with tx() as conn:
        k = _load(conn, user, item_id, lock=True)
        kid = k["id"]

        if decision == "edit":
            return _edit(conn, user, k, body)

        if decision == "submit":
            if k["owner_id"] != user.id:
                require_role(user, REVIEWERS, "submit this item")
            if k["status"] not in ("Draft", "Outdated"):
                raise HttpError(409, f"Cannot submit an item in {k['status']}.")
            _set_status(conn, kid, "Review")
            audit(conn, user.org_id, user.id, "Submitted for review", "{0} entered the review queue", "info", [item_ref(k)])
            return _fresh(conn, user, kid)

        require_role(user, REVIEWERS, "review knowledge")
        if decision == "archive":
            if k["status"] == "Archived":
                raise HttpError(409, "Item is already archived.")
            _set_status(conn, kid, "Archived")
            audit(conn, user.org_id, user.id, "Knowledge archived", f"{{0}} was archived by {user.name}", "info", [item_ref(k)])
            return _fresh(conn, user, kid)
        if decision == "restore":
            if k["status"] not in ("Archived", "Rejected"):
                raise HttpError(409, "Only archived or rejected items can be restored.")
            _set_status(conn, kid, "Draft")
            audit(conn, user.org_id, user.id, "Knowledge restored", "{0} was restored to Draft", "info", [item_ref(k)])
            return _fresh(conn, user, kid)
        if decision == "mark_outdated":
            if k["status"] != "Verified":
                raise HttpError(409, "Only verified items can be marked outdated.")
            _set_status(conn, kid, "Outdated")
            audit(conn, user.org_id, user.id, "Marked outdated", "{0} needs re-verification", "critical", [item_ref(k)])
            return _fresh(conn, user, kid)
        # A Verified item whose review date has passed can be confirmed again without leaving the library first.
        if k["status"] not in ("Review", "Draft", "Outdated") and not (is_overdue(k) and decision in ("approve", "request_changes")):
            raise HttpError(409, f"Item is {k['status']}; only Draft, Review or Outdated items can be reviewed.")
        if k["owner_id"] == user.id:
            raise HttpError(403, "You cannot verify knowledge you own. Another reviewer must approve it.")
        if _author(conn, kid) == user.id:  # giving an item to somebody else does not change who it came from
            raise HttpError(403, "You cannot verify knowledge that you wrote. Another reviewer must approve it.")

        settings = org_settings(conn, user.org_id)
        note_str = str(note) if note else ""
        if decision == "approve":
            if not k["steps"] and len(k["description"]) < 40:
                raise HttpError(422, "Item lacks enough content to verify.")
            ts = now()
            conn.execute(
                "UPDATE knowledge_items SET status='Verified', verified_at=%s, verified_by=%s, review_date=%s WHERE id=%s",
                (ts, user.id, ts + int(settings["reviewIntervalDays"]) * DAY, kid),
            )
            audit(conn, user.org_id, user.id, "Knowledge approved", f"{{0}} was verified by {user.name}", "success", [item_ref(k)])
        elif decision in ("reject", "request_changes") and settings.get("requireReviewNote") and not note_str.strip():
            raise HttpError(422, "Your workspace requires a note when rejecting or requesting changes.")
        elif decision == "reject":
            conn.execute("UPDATE knowledge_items SET status='Rejected' WHERE id=%s", (kid,))
            audit(conn, user.org_id, user.id, "Knowledge rejected", "{0} was rejected{1}", "critical",
                  [item_ref(k), item_ref(k, f": {note_str}" if note_str else "", hidden="")])
        elif decision == "request_changes":
            conn.execute("UPDATE knowledge_items SET status='Draft' WHERE id=%s", (kid,))
            audit(conn, user.org_id, user.id, "Changes requested", f"{user.name} asked for changes on {{0}}", "violet", [item_ref(k)])
        else:
            raise HttpError(400, "Unknown decision")
        conn.execute("UPDATE knowledge_items SET review_note=%s, updated_at=now() WHERE id=%s", (note_str or None, kid))
        reindex_item(conn, kid)
        return _fresh(conn, user, kid)
