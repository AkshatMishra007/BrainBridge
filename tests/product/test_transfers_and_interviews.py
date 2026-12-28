"""Transfer plans that can change, interviews asked for by somebody else, risk per role, and the to-do list."""
import pytest


@pytest.fixture()
def plan(people):
    return people("dana").post("/api/transfers", json={"title": "Backup", "ownerId": "u-maya", "successorId": "u-samira", "area": "Finance operations"}).json()


def test_reviewers_and_hr_may_plan_and_others_may_not(people):
    body = {"ownerId": "u-maya", "successorId": "u-samira", "area": "Finance operations"}
    assert [people(p).post("/api/transfers", json=body).status_code for p in ("marcus", "helen", "theo", "samira")] == [201, 201, 403, 403]


def test_changing_a_plan(people, plan):
    dana, path = people("dana"), f"/api/transfers/{plan['id']}"
    t = dana.patch(path, json={"title": "New title", "successorId": "u-luis", "dueDays": 10}).json()
    assert (t["title"], t["successor"]) == ("New title", "Luis Garcia") and t["due"] != plan["due"]
    assert dana.patch(path, json={"successorId": "u-maya"}).status_code == 422
    assert dana.patch(path, json={"successorId": "u-omar"}).status_code == 422
    assert dana.patch(path, json={"dueDays": "soon"}).status_code == 422
    assert people("theo").patch(path, json={"title": "x"}).status_code == 403 and people("gwen").patch(path, json={"title": "x"}).status_code == 404


def test_tasks_can_be_added_and_removed(people, plan):
    maya, path = people("maya"), f"/api/transfers/{plan['id']}/tasks"
    t = maya.post(path, json={"title": "Sit in on the audit call"}).json()  # she owns the knowledge
    assert t["tasks"][-1]["title"] == "Sit in on the audit call" and t["taskCount"] == plan["taskCount"] + 1
    assert maya.delete(f"{path}/{t['tasks'][-1]['id']}").json()["taskCount"] == plan["taskCount"]
    assert people("samira").post(path, json={"title": "Skip everything"}).status_code == 403
    assert maya.post(path, json={"title": " "}).status_code == 422
    assert maya.delete(f"{path}/tt-1").status_code == 404  # belongs to another plan


def test_a_task_about_a_restricted_item_stays_hidden(people, plan):
    path = f"/api/transfers/{plan['id']}/tasks"
    t = people("dana").post(path, json={"knowledgeId": "k-9", "title": "Learn the payroll key rotation"}).json()
    assert t["tasks"][-1]["hiddenFromSuccessor"] is True
    assert "payroll" not in people("samira").get("/api/transfers").text.lower()
    assert people("samira").delete(f"{path}/{t['tasks'][-1]['id']}").status_code == 403
    assert people("theo").post(path, json={"knowledgeId": "k-9"}).status_code == 403


def test_finished_work_reopens_when_a_task_is_added(people, plan):
    samira = people("samira")
    for task in plan["tasks"]:
        t = people("dana").patch(f"/api/transfers/{plan['id']}/tasks/{task['id']}", json={"status": "Completed", "evidence": "done"}).json()
    assert t["status"] == "Ready for verification"
    assert people("dana").post(f"/api/transfers/{plan['id']}/tasks", json={"title": "One more thing"}).json()["status"] == "In Progress"
    assert people("marcus").post(f"/api/transfers/{plan['id']}/verify", json={"note": "ok"}).status_code == 409
    assert "1 transfer task left" in samira.get("/api/tasks").text


def test_cancelling_and_what_a_verified_plan_refuses(people, plan):
    dana, path = people("dana"), f"/api/transfers/{plan['id']}"
    assert people("samira").delete(path).status_code == 403
    for task in plan["tasks"]:
        dana.patch(f"{path}/tasks/{task['id']}", json={"status": "Completed"})
    assert people("marcus").post(f"{path}/verify", json={"note": "Ran it alone."}).status_code == 201
    assert [dana.patch(path, json={"title": "x"}).status_code, dana.delete(path).status_code, dana.post(f"{path}/tasks", json={"title": "more"}).status_code] == [409] * 3
    other = dana.post("/api/transfers", json={"ownerId": "u-maya", "successorId": "u-luis", "area": "Finance operations"}).json()
    assert dana.delete(f"/api/transfers/{other['id']}").status_code == 200
    assert other["id"] not in dana.get("/api/transfers").text


# ------------------------------------------------------------------ interviews


def test_asking_a_colleague_for_an_interview(people):
    helen, theo = people("helen"), people("theo")
    i = helen.post("/api/interviews", json={"area": "Payments platform", "topic": "Gateway keys", "userId": "u-theo"}).json()
    assert i["requestedBy"] == "Helen Park" and "Gateway keys" in theo.get("/api/tasks").text
    path = f"/api/interviews/{i['id']}"
    assert helen.post(f"{path}/answer", json={"answer": "I answer for him."}).status_code == 404
    theo.post(f"{path}/answer", json={"answer": "First I open the vault, then I run the script, and if it fails I call the lead."})
    seen = next(x for x in helen.get("/api/interviews").json() if x["id"] == i["id"])
    assert seen["messages"] == [] and seen["currentQuestion"] is None and helen.get(path).status_code == 404
    assert helen.delete(path).status_code == 409  # Theo has begun
    done = theo.post(f"{path}/complete").json()["knowledge"]
    assert done["owner"] == "Theo Brooks" and "Gateway keys" not in theo.get("/api/tasks").text


def test_who_may_ask(people):
    body = {"area": "Payments platform", "userId": "u-theo"}
    assert [people(p).post("/api/interviews", json=body).status_code for p in ("dana", "marcus", "maya", "samira")] == [201, 201, 403, 403]
    assert people("dana").post("/api/interviews", json={**body, "userId": "u-omar"}).status_code == 422


def test_discarding(people, interview):
    theo = people("theo")
    i = theo.post("/api/interviews", json={"area": "Payments platform"}).json()
    assert people("maya").delete(f"/api/interviews/{i['id']}").status_code == 404
    assert theo.delete(f"/api/interviews/{i['id']}").status_code == 200 and theo.get(f"/api/interviews/{i['id']}").status_code == 404
    assert theo.delete(f"/api/interviews/{interview['id']}").status_code == 409


def test_the_organization_can_keep_interviews_away_from_the_ai_service(people, monkeypatch):
    from app import ai_provider

    calls = []
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setattr(ai_provider, "_complete", lambda *a, **k: calls.append(a))
    theo = people("theo")

    def interview():
        i = theo.post("/api/interviews", json={"area": "Payments platform"}).json()
        theo.post(f"/api/interviews/{i['id']}/answer", json={"answer": "First I open the console, then I check the queue."})
        assert theo.post(f"/api/interviews/{i['id']}/complete").status_code == 201
        return i["provider"]

    assert "gemini" in interview() and len(calls) == 2
    people("priya").patch("/api/org", json={"settings": {"aiProcessing": False}})
    assert "gemini" not in interview() and len(calls) == 2


# ------------------------------------------------------------------ risk and to-do


def test_risk_per_role(people):
    everything = {r["area"] for r in people("priya").get("/api/risks").json()}
    assert {r["area"] for r in people("helen").get("/api/risks").json()} <= everything and len(everything) > 3
    assert {r["area"] for r in people("theo").get("/api/risks").json()} == {"Payments platform"}  # owns it
    assert {r["area"] for r in people("samira").get("/api/risks").json()} == {"Payments platform"}  # takes it over
    assert people("theo").get("/api/dashboard/summary").json()["criticalRisks"] == sum(r["level"] == "Critical" for r in people("theo").get("/api/risks").json())


def test_requested_changes_are_on_the_to_do_list(people, interview):
    people("marcus").patch(f"/api/knowledge/{interview['knowledge_id']}", json={"decision": "request_changes", "note": "Name the vault path"})
    assert "Name the vault path" in people("theo").get("/api/tasks").text and "Name the vault path" not in people("maya").get("/api/tasks").text


def test_activity_links_only_to_what_opens(people, interview):
    for who in ("theo", "maya", "marcus"):
        for event in people(who).get("/api/activity").json():
            if event["href"]:
                assert people(who).get(f"/api{event['href']}").status_code == 200
    assert any(e["href"] for e in people("theo").get("/api/activity").json())
