"""Decides what a person may read in places that mention knowledge items without being the item itself:
the activity feed and transfer tasks.

An event or task stores a reference to the item it mentions. Permission is checked each time it is shown, never when it
is written, so changing an item's confidentiality takes effect at once, also for everything recorded earlier.
Anything that cannot be checked (an old task or a deleted item) is hidden from everyone except Reviewers, Managers and
Admins.

Policy: whoever may not open a Restricted item is not told that it exists. Its tasks and events are left out instead of
being replaced by neutral text, and every number shown to a person (tasks, progress, status, risk, dashboard, people) is
counted from what that person may see. Otherwise two pages would disagree and the difference would give the item away.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

import psycopg

from .common import REVIEWERS, User, document_visibility_sql, visibility_sql
from .db import all_, by

UNKNOWN_ITEM = "?"  # an old task that names an item we can no longer identify

# Events written before references existed. Only these kinds never contain a title, file name or question.
_OLD_EVENTS_WITHOUT_TITLES = {
    "Organization created", "Teammate added", "Role changed", "Person removed", "Settings updated", "Transfer planned",
    "Successor verified", "Critical risk detected", "Sign-in paused", "Unusual sign-in attempts",
}
_OLD_EVENT_HIDDEN = "Details of this older event are visible to reviewers"
_TOKEN = re.compile(r"\{(\d)\}")


# ------------------------------------------------------------------ references, used by the event writers


def item_ref(item: dict, text: str | None = None, hidden: str = "a restricted item") -> dict:
    return {"kind": "knowledge", "id": item["id"], "text": f'"{item["title"]}"' if text is None else text, "hidden": hidden}


def document_ref(document_id: str, name: str) -> dict:
    return {"kind": "document", "id": document_id, "text": name, "hidden": "a document"}


def interview_ref(interview_id: str, topic: str) -> dict:
    return {"kind": "interview", "id": interview_id, "text": topic, "hidden": "a restricted topic"}


def person_ref(user: User, text: str, hidden: str) -> dict:
    return {"kind": "person", "id": user.id, "text": text, "hidden": hidden}


def fill(template: str, refs: list[dict], shown: Iterable[bool] | None = None) -> str:
    """Puts each reference's text, or its neutral wording, in place of {0}, {1}, ..."""
    flags = [True] * len(refs) if shown is None else list(shown)

    def one_ref(m: re.Match) -> str:
        n = int(m.group(1))
        if n >= len(refs):
            return m.group(0)
        text = refs[n]["text"] if flags[n] else refs[n]["hidden"]
        return text[:1].upper() + text[1:] if m.start() == 0 and not flags[n] else text

    return _TOKEN.sub(one_ref, template)


# ------------------------------------------------------------------ permission checks, used when showing


def visible_items(conn: psycopg.Connection, user: User, ids: Iterable[str]) -> set[str]:
    """Those of the given knowledge items this person may see. Items that no longer exist are never included."""
    where, params = visibility_sql(user, "k")
    return {r["id"] for r in all_(conn, f"SELECT k.id FROM knowledge_items k WHERE {where} AND k.id = ANY(%s)", (*params, list(ids)))}


def events_for(conn: psycopg.Connection, user: User, events: list[dict]) -> list[str | None]:
    """The text of each audit event as this person may read it, or None if they should not know about it."""
    if user.role in REVIEWERS:
        return [e["detail"] for e in events]
    wanted: dict[str, set[str]] = {"knowledge": set(), "document": set(), "interview": set(), "person": set()}
    for e in events:
        for r in e["refs"] or []:
            wanted[r["kind"]].add(r["id"])
    interviews = {
        r["id"]: r["knowledge_id"]
        for r in all_(conn, "SELECT id, knowledge_id FROM interviews WHERE organization_id = %s AND id = ANY(%s)", (user.org_id, list(wanted["interview"])))
    }
    items = visible_items(conn, user, wanted["knowledge"] | {k for k in interviews.values() if k})
    where, params = document_visibility_sql(user, "d")
    documents = {r["id"] for r in all_(conn, f"SELECT d.id FROM documents d WHERE {where} AND d.id = ANY(%s)", (*params, list(wanted["document"])))}
    allowed = {
        "knowledge": items, "document": documents, "person": {user.id},
        "interview": {i for i, k in interviews.items() if k is None or k in items},
    }

    def text(e: dict[str, Any]) -> str | None:
        if e["template"] is None or e["refs"] is None:
            return e["detail"] if e["action"] in _OLD_EVENTS_WITHOUT_TITLES else _OLD_EVENT_HIDDEN
        shown = [r["id"] in allowed[r["kind"]] for r in e["refs"]]
        if any(not ok and r["kind"] != "person" for ok, r in zip(shown, e["refs"])):
            return None
        return fill(e["template"], e["refs"], shown)

    return [text(e) for e in events]


def item_behind(task: dict) -> str | None:
    """The item a task quotes. A task that has the wording of a quoted item but no reference was written by an older
    version (during a roll-out, or after a rollback): treated as unknown, so it is hidden rather than shown."""
    if task["knowledge_item_id"] is None and task["title"].startswith(("Study and explain ", "Close gap: ")):
        return UNKNOWN_ITEM
    return task["knowledge_item_id"]


def tasks_for(conn: psycopg.Connection, user: User, tasks: list[dict]) -> list[dict]:
    """The transfer tasks this person may know about."""
    linked = {i for i in map(item_behind, tasks) if i}
    if user.role in REVIEWERS or not linked:
        return tasks
    allowed = visible_items(conn, user, linked)
    return [t for t in tasks if item_behind(t) is None or item_behind(t) in allowed]


def status_from(tasks: list[dict]) -> str:
    """Status of a plan that is not verified yet."""
    if tasks and all(t["status"] == "Completed" for t in tasks):
        return "Ready for verification"
    return "In Progress" if any(t["status"] != "Pending" for t in tasks) else "Planned"


def plan_for(conn: psycopg.Connection, user: User, plan: dict) -> tuple[list[dict], str]:
    """A plan's tasks and status as this person may see them. The saved status covers all tasks, so where some are left
    out it is worked out again from the rest: "In Progress" with every visible task done would reveal the others."""
    return plans_for(conn, user, [plan])[plan["id"]]


def plans_for(conn: psycopg.Connection, user: User, plans: list[dict]) -> dict[str, tuple[list[dict], str]]:
    """The same for many plans with two queries in total, by the ID of the plan."""
    if not plans:
        return {}
    tasks = all_(
        conn, """SELECT transfer_plan_id, id, title, status, evidence, knowledge_item_id FROM transfer_tasks
                 WHERE transfer_plan_id = ANY(%s) ORDER BY position, id""",
        ([p["id"] for p in plans],),
    )
    everything, visible = by(tasks, "transfer_plan_id"), by(tasks_for(conn, user, tasks), "transfer_plan_id")
    out = {}
    for plan in plans:
        shown = visible.get(plan["id"], [])
        changed = len(shown) < len(everything.get(plan["id"], [])) and plan["status"] != "Verified"
        out[plan["id"]] = shown, status_from(shown) if changed else plan["status"]
    return out


def hidden_from(conn: psycopg.Connection, tasks: dict[str | None, list[dict]]) -> set[str]:
    """IDs of the tasks that these people are not shown, so that whoever does see them knows to handle them. `tasks` has a
    list for each person's ID."""
    hidden: set[str] = set()
    for row in all_(conn, "SELECT id, organization_id, name, email, role, team FROM users WHERE id = ANY(%s)", ([i for i in tasks if i],)):
        person = User(row["id"], row["organization_id"], row["name"], row["email"], row["role"], row["team"])
        theirs = tasks[row["id"]]
        hidden |= {t["id"] for t in theirs} - {t["id"] for t in tasks_for(conn, person, theirs)}
    return hidden


def link_old_tasks(conn: psycopg.Connection) -> None:
    """Tasks created before references existed carry an item's title or gap as plain text. Finds the item by that text,
    preferring a Restricted one if several match. If none matches, the task is marked so that it stays hidden."""
    conn.execute(
        """
        UPDATE transfer_tasks t SET knowledge_item_id = coalesce(
          (SELECT k.id FROM knowledge_items k JOIN transfer_plans p ON p.organization_id = k.organization_id
           WHERE p.id = t.transfer_plan_id
             AND (t.title = 'Study and explain "' || k.title || '"'
                  OR (k.area = p.area AND left(t.title, 11) = 'Close gap: ' AND k.gaps @> jsonb_build_array(substr(t.title, 12))))
           ORDER BY (k.confidentiality = 'Restricted') DESC, k.id LIMIT 1), %s)
        WHERE t.knowledge_item_id IS NULL AND (left(t.title, 18) = 'Study and explain ' OR left(t.title, 11) = 'Close gap: ')
        """,
        (UNKNOWN_ITEM,),
    )
