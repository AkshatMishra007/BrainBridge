"""Uploaded documents can be found by the assistant, with a citation, and are never presented as verified."""
from __future__ import annotations

import base64

FACT = "The zebra invoice reconciliation happens every Thursday at 4pm in the Lisbon office."
QUESTION = "When does the zebra invoice reconciliation happen in Lisbon?"


def upload(client, name="canteen.txt", text=FACT, **extra):
    res = client.post("/api/documents", json={"name": name, "base64": base64.b64encode(text.encode()).decode(), "sizeBytes": len(text), **extra})
    assert res.status_code == 201, res.text
    return res.json()


def ask(client, question=QUESTION):
    res = client.post("/api/assistant/ask", json={"question": question})
    assert res.status_code == 200, res.text
    return res.json()


def test_document_only_question_is_answered_with_a_citation(people):
    doc = upload(people("theo"))
    a = ask(people("samira"))
    assert "Thursday at 4pm" in a["answer"]
    assert [(c["kind"], c["id"], c["title"]) for c in a["citations"]] == [("document", doc["id"], "canteen.txt")]
    assert "[1]" in a["answer"]


def test_document_answers_are_labelled_unverified(people):
    upload(people("theo"))
    a = ask(people("samira"))
    assert a["confidence"] == "Unverified document"
    assert "not been verified" in a["answer"]
    assert all(c["verifiedAt"] is None for c in a["citations"])


def test_label_stays_when_citations_are_switched_off(people):
    upload(people("theo"))
    people("priya").patch("/api/org", json={"settings": {"showCitations": False}})
    a = ask(people("samira"))
    assert a["citations"] == [] and "[1]" not in a["answer"]
    assert "not been verified" in a["answer"] and "canteen.txt" in a["answer"]


def test_verified_knowledge_comes_first(people):
    upload(people("theo"), "recon.txt", "Payment reconciliation workflow notes: how the payment reconciliation workflow works is described by zebras.")
    a = ask(people("samira"), "How does the payment reconciliation workflow work?")
    assert a["citations"][0]["kind"] == "knowledge" and a["citations"][0]["verifiedAt"]
    assert a["confidence"] != "Unverified document"


def test_weak_verified_match_adds_the_document_with_its_label(people):
    """The verified workflow shares two words with the question; the real answer is only in the document."""
    upload(people("theo"), "lisbon.txt", "The payment reconciliation zebra calendar for Lisbon canteens is printed every Thursday.")
    a = ask(people("samira"), "Which payment reconciliation zebra calendar do Lisbon canteens use?")
    kinds = [c["kind"] for c in a["citations"]]
    assert kinds[0] == "knowledge" and kinds[-1] == "document"
    assert a["confidence"] == "Partial evidence"
    assert "printed every Thursday" in a["answer"] and "not been verified" in a["answer"]


def test_other_organizations_documents_are_never_used(people):
    upload(people("theo"))
    a = ask(people("gwen"))
    assert a["confidence"] == "Insufficient evidence" and a["citations"] == [] and a["sources"] == []


def test_unrelated_question_is_still_refused(people):
    upload(people("theo"))
    a = ask(people("samira"), "What is the office wifi password?")
    assert a["confidence"] == "Insufficient evidence" and a["citations"] == []


def test_deleted_document_is_forgotten(people, database):
    doc = upload(people("theo"))
    assert people("theo").delete(f"/api/documents/{doc['id']}").status_code == 200
    assert ask(people("samira"))["confidence"] == "Insufficient evidence"
    assert database("SELECT count(*) FROM document_chunks WHERE document_id = %s", (doc["id"],)) == [(0,)]


def test_evidence_of_a_restricted_item_is_hidden(people):
    """k-9 is the Restricted demo item. Its evidence must not leak through the assistant or the Documents page."""
    doc = upload(people("maya"), knowledgeId="k-9")
    assert doc["linkedItems"] == 1
    samira = people("samira")
    a = ask(samira)
    assert a["confidence"] == "Insufficient evidence" and "canteen.txt" not in str(a)
    assert samira.get(f"/api/documents/{doc['id']}").status_code == 404
    assert "canteen.txt" not in samira.get("/api/documents").text
    assert "Thursday at 4pm" in ask(people("marcus"))["answer"]


def test_long_documents_are_split_and_the_right_part_is_quoted(people, database):
    filler = " ".join(f"Paragraph {n} covers routine warehouse stock counting and shelf labels." for n in range(400))
    doc = upload(people("theo"), "manual.txt", f"{filler} {FACT} {filler}")
    chunks = database("SELECT chunk FROM document_chunks WHERE document_id = %s ORDER BY position", (doc["id"],))
    assert len(chunks) > 10 and max(len(c.split()) for (c,) in chunks) <= 160
    a = ask(people("samira"))
    assert "Thursday at 4pm" in a["answer"] and len(a["answer"]) < 2500


def test_file_without_text_is_not_called_indexed(people):
    doc = upload(people("theo"), "scan.pdf", "%PDF-1.4 no text here")
    assert doc["status"] == "Failed"


def test_documents_uploaded_before_this_feature_are_indexed_at_start(people, database):
    from app.db import tx
    from app.embeddings import index_missing_documents

    doc = upload(people("theo"))
    database("DELETE FROM document_chunks")
    assert ask(people("samira"))["confidence"] == "Insufficient evidence"
    with tx() as conn:
        assert index_missing_documents(conn) >= 1
    with tx() as conn:
        assert index_missing_documents(conn) == 0
    assert ask(people("samira"))["citations"][0]["id"] == doc["id"]
