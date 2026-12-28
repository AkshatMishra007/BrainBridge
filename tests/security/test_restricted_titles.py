"""The title and contents of a Restricted item stay hidden from people who may not open it, everywhere.

Rule: Reviewers, Managers, Admins and the item's owner may see it. The check is made each time something is shown, so it
also covers events and tasks stored earlier and items whose confidentiality changes later.

k-9 "Payroll export credentials rotation" is the Restricted demo item, owned by Maya, in area "Finance operations".
"""
from __future__ import annotations

import json

import pytest
from test_document_retrieval import ask, upload

ITEM = "k-9"
TITLE = "Payroll export credentials"
GAP = "moonstone vault path is missing"
NOTE = "the moonstone vault is out of date"
OUTSIDERS = ["samira", "theo", "helen"]  # Successor, Employee, HR
INSIDERS = ["maya", "marcus", "dana", "priya"]  # owner, Reviewer, Manager, Admin


@pytest.fixture(autouse=True)
def gap(people, database):
    database("UPDATE knowledge_items SET gaps = %s::jsonb WHERE id = %s", (json.dumps([GAP]), ITEM))


def feed(client):
    return client.get("/api/activity").json()


def event(client, action):
    return next(e for e in feed(client) if e["title"] == action)


def decide(people, decision, who="marcus", item=ITEM, **extra):
    res = people(who).patch(f"/api/knowledge/{item}", json={"decision": decision, **extra})
    assert res.status_code == 200, res.text


# ------------------------------------------------------------------ activity feed

def edited(p, db):
    decide(p, "edit", title=f"{TITLE} v2")


def archived(p, db):
    decide(p, "archive")


def restored(p, db):
    decide(p, "archive")
    decide(p, "restore")


def submitted(p, db):
    restored(p, db)
    decide(p, "submit")


def outdated(p, db):
    decide(p, "mark_outdated")


def approved(p, db):
    outdated(p, db)
    decide(p, "approve")


def rejected(p, db):
    outdated(p, db)
    decide(p, "reject", note=f"{TITLE}: {NOTE}")


def changes_requested(p, db):
    outdated(p, db)
    decide(p, "request_changes", note=NOTE)


def linked(p, db):
    doc = upload(p("dana"), f"{TITLE}.txt")
    p("dana").patch(f"/api/documents/{doc['id']}", json={"link": ITEM})


def uploaded(p, db):
    upload(p("maya"), f"{TITLE}.txt", knowledgeId=ITEM)


def capture(p, db):
    """Maya is interviewed about it; the new item is made Restricted afterwards."""
    maya = p("maya")
    i = maya.post("/api/interviews", json={"area": "Finance operations", "topic": TITLE}).json()
    maya.post(f"/api/interviews/{i['id']}/answer", json={"answer": "First I open the vault console, then I run the export script and check the ledger."})
    k = maya.post(f"/api/interviews/{i['id']}/complete").json()["knowledge"]
    assert k["title"].startswith(TITLE)
    db("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = %s", (k["id"],))
    return i["id"]


def exported(p, db):
    p("marcus").get(f"/api/handover/{capture(p, db)}/docx")


def plan(p, who="dana", successor="u-samira"):
    res = p(who).post("/api/transfers", json={"title": "Finance backup", "ownerId": "u-maya", "successorId": successor, "area": "Finance operations"})
    assert res.status_code == 201
    return res.json()


def study_task(tasks):
    return next(t for t in tasks if TITLE in t["title"])


def task_done(p, db):
    t = plan(p)
    p("dana").patch(f"/api/transfers/{t['id']}/tasks/{study_task(t['tasks'])['id']}", json={"status": "Completed"})


CATEGORIES = {
    "Knowledge edited": edited, "Knowledge archived": archived, "Knowledge restored": restored, "Submitted for review": submitted,
    "Marked outdated": outdated, "Knowledge approved": approved, "Knowledge rejected": rejected, "Changes requested": changes_requested,
    "Evidence linked": linked, "Document uploaded": uploaded, "Interview started": capture, "New interview completed": capture,
    "Handover exported": exported, "Transfer task completed": task_done,
}


@pytest.mark.parametrize("action", CATEGORIES)
def test_feed_hides_the_title_from_outsiders_only(people, database, action):
    CATEGORIES[action](people, database)
    about_it = {e["id"] for e in feed(people("marcus")) if TITLE in e["detail"]}
    assert about_it
    for name in OUTSIDERS:
        shown = feed(people(name))
        assert not about_it & {e["id"] for e in shown}  # not even that something happened
        text = json.dumps(shown)
        assert "Payroll" not in text and "moonstone" not in text and "restricted" not in text.lower(), name
    for name in INSIDERS:
        if action != "Changes requested" or name != "maya":
            assert TITLE in event(people(name), action)["detail"], name


def test_rejection_note_stays_visible_to_those_who_may_see_the_item(people, database):
    rejected(people, database)
    assert NOTE in event(people("maya"), "Knowledge rejected")["detail"]
    assert "Knowledge rejected" not in json.dumps(feed(people("samira")))


def test_deleted_and_unlinked_evidence(people):
    doc = upload(people("maya"), f"{TITLE}.txt", knowledgeId=ITEM)
    people("dana").patch(f"/api/documents/{doc['id']}", json={"unlink": ITEM})
    people("dana").patch(f"/api/documents/{doc['id']}", json={"link": ITEM})
    people("dana").delete(f"/api/documents/{doc['id']}")
    for name in OUTSIDERS:
        assert "Payroll" not in json.dumps(feed(people(name)))
    assert TITLE in event(people("marcus"), "Document deleted")["detail"]


def test_questions_are_shown_only_to_the_person_and_reviewers(people):
    """A question can name a Restricted item, and what someone asked is nobody else's business."""
    ask(people("maya"), f"How does {TITLE} rotation work?")
    assert TITLE in event(people("maya"), "Assistant query")["detail"]
    assert TITLE in event(people("marcus"), "Assistant query")["detail"]
    for name in OUTSIDERS:
        assert event(people(name), "Assistant query")["detail"] == "Maya Chen asked a question"


def test_ordinary_events_still_name_their_item(people):
    decide(people, "mark_outdated", item="k-1")
    for name in OUTSIDERS:
        assert event(people(name), "Marked outdated")["detail"] == '"Payment reconciliation workflow" needs re-verification'


def test_feed_follows_later_confidentiality_changes(people, database):
    decide(people, "mark_outdated", item="k-1")
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = 'k-1'")
    assert "Payment reconciliation" not in json.dumps(feed(people("samira")))
    assert "Payment reconciliation" in event(people("marcus"), "Marked outdated")["detail"]
    database("UPDATE knowledge_items SET confidentiality = 'Internal' WHERE id = 'k-1'")
    assert "Payment reconciliation" in event(people("samira"), "Marked outdated")["detail"]


OLD_ACTIONS = [
    "Knowledge edited", "Submitted for review", "Knowledge archived", "Knowledge restored", "Marked outdated", "Knowledge approved",
    "Knowledge rejected", "Changes requested", "Interview started", "New interview completed", "Document uploaded", "Evidence linked",
    "Evidence unlinked", "Document deleted", "Handover exported", "Transfer task completed", "Assistant query", "Something unknown",
]


@pytest.mark.parametrize("action", OLD_ACTIONS)
def test_events_stored_before_this_change_do_not_reveal_titles(people, database, action):
    database(
        "INSERT INTO audit_events (id, organization_id, actor_id, action, detail) VALUES ('a-old', 'org-acme', 'u-marcus', %s, %s)",
        (action, f'"{TITLE}" {NOTE}'),
    )
    for name in OUTSIDERS + ["maya"]:  # nothing links an old event to its item, so only reviewing roles see the text
        shown = event(people(name), action)["detail"]
        assert "Payroll" not in shown and "moonstone" not in shown and shown
    assert TITLE in event(people("marcus"), action)["detail"]


def test_old_events_that_never_name_items_stay_readable(people, database):
    database("INSERT INTO audit_events (id, organization_id, action, detail) VALUES ('a-old', 'org-acme', 'Role changed', 'Ari Williams is now HR')")
    assert event(people("samira"), "Role changed")["detail"] == "Ari Williams is now HR"


# ------------------------------------------------------------------ transfer tasks

def tasks_for(client, plan_id):
    return next(t for t in client.get("/api/transfers").json() if t["id"] == plan_id)["tasks"]


def test_transfer_tasks_hide_restricted_items_from_the_successor(people):
    t = plan(people)
    assert TITLE in json.dumps(t) and GAP in json.dumps(t)  # the Manager who created it may see them
    for name in OUTSIDERS:
        shown = tasks_for(people(name), t["id"])
        assert "Payroll" not in json.dumps(shown) and "moonstone" not in json.dumps(shown)
        assert len(shown) == len(t["tasks"]) - 2  # the item and its gap: left out, not replaced by neutral text
        assert 'Study and explain "Payment reconciliation workflow"' in [x["title"] for x in shown]  # ordinary work stays clear
    for name in INSIDERS:
        shown = json.dumps(tasks_for(people(name), t["id"]))
        assert TITLE in shown and GAP in shown


def test_creating_and_updating_a_plan_reveals_nothing_to_hr_or_the_successor(people):
    t = plan(people, who="helen")
    assert "Payroll" not in json.dumps(t) and "moonstone" not in json.dumps(t)
    for task in t["tasks"]:  # the successor can still work through every task
        res = people("samira").patch(f"/api/transfers/{t['id']}/tasks/{task['id']}", json={"status": "Completed"})
        assert res.status_code == 200 and "Payroll" not in res.text and "moonstone" not in res.text
    assert res.json()["status"] == "Ready for verification"


def test_task_evidence_about_a_restricted_item_is_hidden_too(people):
    t = plan(people)
    task = study_task(t["tasks"])
    people("maya").patch(f"/api/transfers/{t['id']}/tasks/{task['id']}", json={"status": "In Progress", "evidence": f"Showed {TITLE}"})
    assert "Payroll" not in json.dumps(tasks_for(people("samira"), t["id"]))
    assert f"Showed {TITLE}" in json.dumps(tasks_for(people("marcus"), t["id"]))


def test_tasks_follow_later_confidentiality_changes(people, database):
    t = plan(people)
    task = 'Study and explain "Payment reconciliation workflow"'
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = 'k-1'")
    assert "Payment reconciliation" not in json.dumps(tasks_for(people("samira"), t["id"]))
    assert task in [x["title"] for x in tasks_for(people("maya"), t["id"])]
    database("UPDATE knowledge_items SET confidentiality = 'Internal' WHERE id IN ('k-1', %s)", (ITEM,))
    shown = json.dumps(tasks_for(people("samira"), t["id"]))
    assert "Payment reconciliation" in shown and TITLE in shown


def test_task_of_a_deleted_item_stays_hidden(people, database):
    t = plan(people)
    database("DELETE FROM knowledge_items WHERE id = %s", (ITEM,))
    assert "Payroll" not in json.dumps(tasks_for(people("samira"), t["id"]))


@pytest.fixture()
def restart(app, monkeypatch):
    from app import db

    def run():
        monkeypatch.setattr(db, "_ready", False)
        db.ensure_ready()

    return run


def test_plans_created_before_this_change_are_protected_after_the_update(people, database, restart):
    """An older database: no link from a task to its item, and no structured events."""
    t = plan(people)
    database("ALTER TABLE transfer_tasks DROP COLUMN IF EXISTS knowledge_item_id")
    database("ALTER TABLE audit_events DROP COLUMN IF EXISTS template, DROP COLUMN IF EXISTS refs")
    database(
        """INSERT INTO transfer_tasks (id, transfer_plan_id, position, title, status)
           VALUES ('tt-lost', %s, 90, 'Study and explain "Payroll export, its former title"', 'Pending')""", (t["id"],),
    )
    restart()
    for name in OUTSIDERS:
        shown = json.dumps(tasks_for(people(name), t["id"]))
        assert "Payroll" not in shown and "moonstone" not in shown
        assert "Payment reconciliation workflow" in shown
    assert TITLE in json.dumps(tasks_for(people("maya"), t["id"]))
    assert "its former title" in json.dumps(tasks_for(people("marcus"), t["id"]))
    restart()  # and again: nothing changes the second time
    assert "Payroll" not in json.dumps(tasks_for(people("samira"), t["id"]))


# ------------------------------------------------------------------ everything else

def test_an_ordinary_item_does_not_name_a_hidden_document(people):
    doc = upload(people("dana"), "moonstone.txt", knowledgeId="k-1")
    assert "moonstone.txt" in people("samira").get("/api/knowledge/k-1").text
    people("dana").patch(f"/api/documents/{doc['id']}", json={"link": ITEM})
    assert "moonstone.txt" not in people("samira").get("/api/knowledge/k-1").text
    assert "moonstone.txt" not in people("samira").get("/api/knowledge").text
    assert "moonstone.txt" in people("marcus").get("/api/knowledge/k-1").text


def test_interviewed_person_who_may_not_see_the_restricted_item_cannot_open_its_handover(people, database):
    """The handover contains reviewers' edits, so having given the interview is not enough."""
    interview = capture(people, database)
    assert people("maya").get(f"/api/handover/{interview}").status_code == 200
    database("UPDATE knowledge_items SET owner_id = 'u-nina' WHERE source_interview_id = %s", (interview,))
    assert people("maya").get(f"/api/handover/{interview}").status_code == 404
    assert people("nina").get(f"/api/handover/{interview}").status_code == 200


def test_no_response_reveals_a_restricted_item(people, database):
    """Do everything that mentions the item, then read every page of the API as each outsider."""
    interview = capture(people, database)
    for run in (edited, linked, uploaded, submitted, rejected, changes_requested, approved, task_done):
        run(people, database)
        if run in (submitted, rejected, changes_requested):
            database("UPDATE knowledge_items SET status = 'Verified' WHERE id = %s", (ITEM,))
    ask(people("maya"), f"{TITLE} {GAP}")
    documents = [d["id"] for d in people("marcus").get("/api/documents").json()]
    items = [r[0] for r in database("SELECT id FROM knowledge_items WHERE organization_id = 'org-acme'")]
    interviews = [r[0] for r in database("SELECT id FROM interviews WHERE organization_id = 'org-acme'")]
    paths = ["/api/session", "/api/users", "/api/org", "/api/knowledge", "/api/documents", "/api/interviews", "/api/transfers",
             "/api/risks", "/api/dashboard/summary", "/api/activity", "/api/healthz", f"/api/handover/{interview}", f"/api/handover/{interview}/docx"]
    paths += [f"/api/knowledge?status={s}" for s in ("All", "Draft", "Review", "Verified", "Outdated", "Archived", "Rejected")]
    paths += [f"/api/knowledge?query={q}" for q in ("Payroll", "moonstone")]
    paths += [f"/api/documents/{d}" for d in documents] + [f"/api/knowledge/{k}" for k in items] + [f"/api/interviews/{i}" for i in interviews]
    questions = [f"How do I handle {TITLE}?", "payroll export credentials rotation", "What is the moonstone vault path?", "How does payment reconciliation work?"]
    for name in OUTSIDERS:
        client = people(name)
        for path in paths:
            res = client.get(path)
            assert res.status_code < 500
            assert "payroll" not in res.text.lower() and "moonstone" not in res.text.lower(), (name, path)
        for q in questions:
            a = ask(client, q)
            shown = json.dumps({k: v for k, v in a.items() if k != "retrieval"}).lower()
            assert "payroll" not in shown and "moonstone" not in shown and ITEM not in json.dumps(a), (name, q)
    assert "payroll" in people("marcus").get("/api/activity").text.lower()
