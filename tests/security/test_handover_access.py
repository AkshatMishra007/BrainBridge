"""The handover document must follow the access rules of its interview and knowledge item.

Rule under test:
  * the interviewed expert, the item's owner, and Reviewers / Managers / Admins may open it at any stage;
  * everyone else in the organization may open it only when the item is Verified and visible to them;
  * the Word export and the transcript follow exactly the same rule as the page.
"""
from __future__ import annotations

import io
import zipfile

import pytest
from conftest import MARKER


def both(client, interview_id):
    """The JSON page and the Word export."""
    return client.get(f"/api/handover/{interview_id}"), client.get(f"/api/handover/{interview_id}/docx")


def assert_refused(client, interview_id, *statuses):
    for res in both(client, interview_id):
        assert res.status_code in statuses, res.text
        assert set(res.json()) == {"error"}
        assert MARKER not in res.text


def assert_full(client, interview_id):
    page, word = both(client, interview_id)
    assert page.status_code == 200, page.text
    transcript = page.json()["transcript"]
    assert len(transcript) >= 3 and all(MARKER in t["answer"] for t in transcript)
    assert word.status_code == 200
    assert MARKER in zipfile.ZipFile(io.BytesIO(word.content)).read("word/document.xml").decode()


def approve(people, interview):
    res = people("marcus").patch(f"/api/knowledge/{interview['knowledge_id']}", json={"decision": "approve"})
    assert res.json()["status"] == "Verified"


def test_requires_sign_in(people, interview):
    assert_refused(people(None), interview["id"], 401)


def test_other_organization_cannot_open_it(people, interview):
    approve(people, interview)
    assert_refused(people("gwen"), interview["id"], 404)


def test_unknown_interview(people):
    assert_refused(people("priya"), "i-does-not-exist", 404)


@pytest.mark.parametrize("name", ["samira", "ari", "helen"])
def test_colleagues_cannot_open_an_unverified_handover(people, interview, name):
    client = people(name)
    assert client.me["role"] in ("Successor", "Employee", "HR")
    assert_refused(client, interview["id"], 403)


def test_the_expert_can_open_their_own_draft(people, interview):
    assert_full(people("theo"), interview["id"])


@pytest.mark.parametrize("name", ["marcus", "dana", "priya"])
def test_reviewer_manager_admin_can_open_a_draft(people, interview, name):
    assert_full(people(name), interview["id"])


def test_verified_handover_opens_for_the_successor_with_its_transcript(people, interview):
    approve(people, interview)
    assert_full(people("samira"), interview["id"])


def test_verified_but_restricted_is_hidden_from_colleagues(people, interview, database):
    approve(people, interview)
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = %s", (interview["knowledge_id"],))
    assert_refused(people("samira"), interview["id"], 404)  # same answer as the knowledge item itself
    assert people("samira").get(f"/api/knowledge/{interview['knowledge_id']}").status_code == 404
    assert_full(people("theo"), interview["id"])
    assert_full(people("marcus"), interview["id"])


@pytest.mark.parametrize("status", ["Draft", "Outdated", "Archived", "Rejected"])
def test_losing_verified_status_closes_it_again(people, interview, database, status):
    approve(people, interview)
    database("UPDATE knowledge_items SET status = %s WHERE id = %s", (status, interview["knowledge_id"]))
    assert_refused(people("samira"), interview["id"], 403)
    assert_full(people("marcus"), interview["id"])


def test_unfinished_interview_does_not_reveal_itself(people):
    i = people("theo").post("/api/interviews", json={"area": "Payments platform", "topic": "Half done"}).json()
    assert_refused(people("samira"), i["id"], 404)
    assert_refused(people("theo"), i["id"], 409)


def test_the_raw_interview_stays_private_after_verification(people, interview):
    approve(people, interview)
    res = people("samira").get(f"/api/interviews/{interview['id']}")
    assert res.status_code == 404 and MARKER not in res.text


def test_word_export_is_recorded(people, interview, database):
    people("marcus").get(f"/api/handover/{interview['id']}/docx")
    rows = database("SELECT actor_id FROM audit_events WHERE action = 'Handover exported'")
    assert rows == [("u-marcus",)]
