"""A document linked to a Restricted item follows that item's access rule, for everyone, including its uploader.

Rule under test: Reviewers, Managers and Admins see every document in their organization. Anyone else sees a document
unless at least one linked item is Restricted and owned by somebody else. Having uploaded the file makes no difference.
The Documents page, the document text, its links and the assistant must all give the same answer.
"""
from __future__ import annotations

import pytest
from test_document_retrieval import ask, upload


@pytest.fixture()
def items(database, people):
    """k-1: ordinary, owned by Maya. k-9: Restricted, owned by Maya. k-2: made Restricted and owned by Theo."""
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = 'k-2'")
    return {"ordinary": "k-1", "maya_restricted": "k-9", "theo_restricted": "k-2"}


def link(people, doc, item, who="dana"):
    res = people(who).patch(f"/api/documents/{doc['id']}", json={"link": item})
    assert res.status_code == 200, res.text


def assert_visible(client, doc):
    assert doc["id"] in [d["id"] for d in client.get("/api/documents").json()]
    detail = client.get(f"/api/documents/{doc['id']}")
    assert detail.status_code == 200 and "Thursday at 4pm" in detail.json()["text"]
    answer = ask(client)
    assert "Thursday at 4pm" in answer["answer"]
    assert doc["id"] in [c["id"] for c in answer["citations"]]


def assert_hidden(client, doc):
    listing = client.get("/api/documents")
    assert doc["id"] not in listing.text and doc["name"] not in listing.text
    for res in (
        client.get(f"/api/documents/{doc['id']}"),
        client.patch(f"/api/documents/{doc['id']}", json={"area": "Mine"}),
        client.delete(f"/api/documents/{doc['id']}"),
    ):
        assert res.status_code == 404 and "Thursday" not in res.text
    answer = ask(client)
    assert answer["confidence"] == "Insufficient evidence"
    assert doc["name"] not in str(answer) and "Thursday at 4pm" not in str(answer)


def test_uploader_sees_their_own_unlinked_document(people):
    assert_visible(people("theo"), upload(people("theo")))


def test_uploader_sees_a_document_linked_to_an_ordinary_item(people, items):
    doc = upload(people("theo"))
    link(people, doc, items["ordinary"])
    assert_visible(people("theo"), doc)
    assert_visible(people("samira"), doc)


def test_uploader_loses_access_when_a_restricted_item_is_linked(people, items):
    doc = upload(people("theo"))
    assert_visible(people("theo"), doc)
    link(people, doc, items["maya_restricted"])
    assert_hidden(people("theo"), doc)
    assert_hidden(people("samira"), doc)
    assert_visible(people("maya"), doc)  # owns the Restricted item
    assert_visible(people("marcus"), doc)
    assert_visible(people("dana"), doc)


def test_owner_of_the_restricted_item_keeps_their_own_evidence(people, items):
    doc = upload(people("theo"), knowledgeId=items["theo_restricted"])
    assert_visible(people("theo"), doc)
    assert_hidden(people("samira"), doc)


def test_one_inaccessible_restricted_link_is_enough_to_hide_it(people, items):
    """Linked to one Restricted item Theo owns and one he may not see: the stricter item decides."""
    doc = upload(people("theo"), knowledgeId=items["theo_restricted"])
    assert_visible(people("theo"), doc)
    link(people, doc, items["maya_restricted"])
    assert_hidden(people("theo"), doc)
    assert_hidden(people("maya"), doc)  # may see k-9 but not k-2
    assert_visible(people("marcus"), doc)


def test_access_follows_changes_to_the_linked_item(people, items, database):
    doc = upload(people("theo"))
    link(people, doc, items["ordinary"])
    assert_visible(people("theo"), doc)
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = %s", (items["ordinary"],))
    assert_hidden(people("theo"), doc)
    database("UPDATE knowledge_items SET confidentiality = 'Internal' WHERE id = %s", (items["ordinary"],))
    assert_visible(people("theo"), doc)
    link(people, doc, items["maya_restricted"])
    assert_hidden(people("theo"), doc)
    assert people("dana").patch(f"/api/documents/{doc['id']}", json={"unlink": items["maya_restricted"]}).status_code == 200
    assert_visible(people("theo"), doc)


def test_restricted_item_without_an_owner_is_not_open_to_everyone(people, items, database):
    doc = upload(people("theo"))
    link(people, doc, items["maya_restricted"])
    database("UPDATE knowledge_items SET owner_id = NULL WHERE id = %s", (items["maya_restricted"],))
    assert_hidden(people("theo"), doc)
    assert_visible(people("marcus"), doc)


def test_a_verified_answer_does_not_name_a_hidden_document(people, items):
    """Related sources beside a verified answer follow the same rule."""
    doc = upload(people("theo"), "secret-recon.txt", "Payment reconciliation workflow zebra Thursday at 4pm notes.")
    link(people, doc, items["maya_restricted"])
    question = "How does the payment reconciliation workflow work?"
    assert "secret-recon.txt" not in str(ask(people("theo"), question))
    assert "secret-recon.txt" in str(ask(people("marcus"), question))


def test_the_activity_feed_does_not_name_the_restricted_item(people, items):
    doc = upload(people("theo"))
    link(people, doc, items["maya_restricted"])
    feed = people("theo").get("/api/activity").text
    assert "Evidence linked" not in feed and "Payroll export" not in feed
    assert "Evidence linked" in people("maya").get("/api/activity").text
