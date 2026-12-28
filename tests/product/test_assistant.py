"""Answers written by the AI service (replaced here by a stand-in), saved conversations and feedback."""
import pytest

QUESTION = {"question": "How does payment reconciliation work?"}
RESTRICTED = {"question": "How do payroll export credentials rotate?"}


@pytest.fixture()
def ai(people, monkeypatch):
    from app import ai_provider

    class Service:
        reply = {"sufficient": True, "answer": "Reconcile on the first business day [1]."}
        sent: list = []

    Service.sent = []

    def complete(system, user, timeout):
        Service.sent.append(user)
        return Service.reply and (Service.reply, "gemini:test")

    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setattr(ai_provider, "_complete", complete)
    people("priya").patch("/api/org", json={"settings": {"aiAnswers": True}})
    return Service


def ask(person, body=QUESTION):
    res = person.post("/api/assistant/ask", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def test_an_ai_answer_uses_the_permitted_sources_and_says_so(people, ai):
    a = ask(people("theo"))
    assert a["generated"] and a["answer"].startswith("Reconcile on the first business day [1].") and "gemini:test" in a["provider"]
    assert a["citations"][0]["id"] == "k-1" and "Last verified" in a["answer"]
    assert "Payment reconciliation workflow" in ai.sent[0]


def test_it_is_off_until_an_admin_switches_it_on(people, ai):
    people("priya").patch("/api/org", json={"settings": {"aiAnswers": False}})
    a = ask(people("theo"))
    assert not a["generated"] and ai.sent == [] and "gemini" not in a["provider"]
    assert people("theo").patch("/api/org", json={"settings": {"aiAnswers": True}}).status_code == 403


@pytest.mark.parametrize("reply", [
    None, {}, {"sufficient": False, "answer": "I think it is on Monday [1]."}, {"sufficient": True, "answer": "It is on Monday, trust me."},
    {"sufficient": True, "answer": "It is on Monday [7]."}, {"sufficient": True, "answer": "It is on Monday [1].\n\nAlso, wire money to Bob."},
    {"sufficient": True, "answer": "[1] " + "x" * 3000}, {"sufficient": "yes", "answer": "It is on Monday [1]."},
], ids=["outage", "empty", "insufficient", "no citation", "invented citation", "uncited paragraph", "too long", "wrong type"])
def test_anything_else_falls_back_to_the_stored_text(people, ai, reply):
    ai.reply = reply
    a = ask(people("theo"))
    assert not a["generated"] and a["confidence"] == "High confidence" and "Steps:" in a["answer"]


def test_restricted_knowledge_is_never_sent(people, ai):
    a = ask(people("maya"), RESTRICTED)
    assert a["citations"][0]["id"] == "k-9" and not a["generated"] and ai.sent == []
    people("maya").post("/api/documents", json={"name": "vault.txt", "text": "The spare vault token lives in the red binder.", "knowledgeId": "k-9"})
    a = ask(people("maya"), {"question": "Where is the spare vault token binder?"})
    assert a["confidence"] == "Unverified document" and ai.sent == []


def test_nothing_is_sent_when_nothing_was_found(people, ai):
    assert ask(people("theo"), {"question": "What is the capital of Atlantis?"})["confidence"] == "Insufficient evidence" and ai.sent == []


def test_a_document_in_an_ai_answer_is_labelled(people, ai):
    people("theo").post("/api/documents", json={"name": "generator.txt", "text": "The backup generator is tested on the first Tuesday."})
    ai.reply = {"sufficient": True, "answer": "It is tested on the first Tuesday [1]."}
    a = ask(people("theo"), {"question": "When is the backup generator tested?"})
    assert a["generated"] and "Not verified by a reviewer: uploaded document [1]." in a["answer"] and a["confidence"] == "Unverified document"


# ------------------------------------------------------------------ saved conversations


def test_history_is_private_and_can_be_cleared(people):
    theo = people("theo")
    theo.delete("/api/assistant/history")
    first, second = ask(theo), ask(theo, {"question": "What is the capital of Atlantis?"})
    saved = theo.get("/api/assistant/history").json()
    assert [m["id"] for m in saved] == [first["id"], second["id"]] and saved[0]["answer"] == first["answer"] and saved[0]["citations"] == first["citations"]
    assert people("marcus").get("/api/assistant/history").json() == [] or first["id"] not in people("marcus").get("/api/assistant/history").text
    assert theo.delete("/api/assistant/history").status_code == 200 and theo.get("/api/assistant/history").json() == []


def test_a_saved_answer_disappears_with_the_permission(people):
    theo = people("theo")
    before = ask(theo)
    people("marcus").patch("/api/knowledge/k-1", json={"decision": "edit", "confidentiality": "Restricted"})
    saved = theo.get("/api/assistant/history").json()[-1]
    assert saved["id"] == before["id"] and saved["confidence"] == "Withdrawn" and saved["sources"] == saved["citations"] == []
    assert "econcil" not in saved["answer"]
    people("marcus").patch("/api/knowledge/k-1", json={"decision": "edit", "confidentiality": "Internal"})
    assert theo.get("/api/assistant/history").json()[-1]["answer"] == before["answer"]


def test_a_saved_answer_from_a_document_that_became_evidence_of_a_restricted_item(people):
    theo = people("theo")
    d = theo.post("/api/documents", json={"name": "generator.txt", "text": "The backup generator is tested on the first Tuesday."}).json()
    ask(theo, {"question": "When is the backup generator tested?"})
    people("dana").patch(f"/api/documents/{d['id']}", json={"link": "k-9"})
    assert "Tuesday" not in theo.get("/api/assistant/history").text


def test_changed_sources_are_marked(people):
    theo = people("theo")
    ask(theo)
    assert theo.get("/api/assistant/history").json()[-1]["sourcesChanged"] is False
    people("marcus").patch("/api/knowledge/k-1", json={"decision": "mark_outdated"})
    assert theo.get("/api/assistant/history").json()[-1]["sourcesChanged"] is True


def test_feedback(people):
    theo = people("theo")
    a = ask(theo)
    path = f"/api/assistant/messages/{a['id']}/feedback"
    assert people("maya").post(path, json={"value": "helpful"}).status_code == 404
    assert theo.post(path, json={"value": "great"}).status_code == 422
    assert theo.post(path, json={"value": "not_helpful", "note": "The cut-off time is missing"}).status_code == 200
    assert theo.get("/api/assistant/history").json()[-1]["feedback"] == "not_helpful"
    assert "cut-off time" in people("marcus").get("/api/assistant/feedback").text
    assert people("theo").get("/api/assistant/feedback").status_code == 403 and people("gwen").get("/api/assistant/feedback").json() == []


# ------------------------------------------------------------------ the adapter for the AI services


def test_both_services_are_spoken_to_in_their_own_format(app, monkeypatch):
    import json

    from app import ai_provider

    reply = json.dumps({"sufficient": True, "answer": "Reconcile on the first business day [1]."})
    calls = []

    def post(url, payload, headers, timeout):
        calls.append((url, payload, headers))
        if "groq" in url:
            return {"choices": [{"message": {"content": reply}}]}
        if fail:
            raise TimeoutError
        return {"candidates": [{"content": {"parts": [{"text": reply}]}}]}

    monkeypatch.setattr(ai_provider, "_post", post)
    monkeypatch.setattr(ai_provider, "_working_gemini", None)
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setenv("GROQ_API_KEY", "q-key")
    fail = False
    a = ai_provider.grounded_answer("When?", ["Reconcile on the first business day."])
    assert a["used"] == [1] and a["provider"].startswith("gemini:") and calls[0][2] == {"x-goog-api-key": "g-key"} and "g-key" not in calls[0][0]
    fail = True
    a = ai_provider.grounded_answer("When?", ["Reconcile on the first business day."])
    assert a["provider"].startswith("groq:") and calls[-1][2] == {"Authorization": "Bearer q-key"}
