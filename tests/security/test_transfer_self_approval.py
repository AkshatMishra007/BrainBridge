"""Nobody may approve their own successor readiness, whatever their role."""
from __future__ import annotations

import pytest

NOTE = {"note": "Ran a recovery drill unaided"}


def ready_plan(people, successor: str) -> str:
    """A transfer from Theo to `successor` with every task completed."""
    planner = people("dana" if successor != "dana" else "priya")
    plan = planner.post(
        "/api/transfers",
        json={"title": "Backup", "ownerId": "u-theo", "successorId": f"u-{successor}", "area": "Payments platform"},
    ).json()
    assert plan["successorId"] == f"u-{successor}"
    for task in plan["tasks"]:
        res = planner.patch(f"/api/transfers/{plan['id']}/tasks/{task['id']}", json={"status": "Completed"})
        assert res.status_code == 200
    return plan["id"]


def state(database, plan_id):
    return database("SELECT status, verified_by FROM transfer_plans WHERE id = %s", (plan_id,))[0]


@pytest.mark.parametrize("name,role", [("ari", "Employee"), ("samira", "Successor"), ("dana", "Manager"), ("marcus", "Reviewer"), ("priya", "Admin")])
def test_successor_cannot_approve_themselves(people, database, name, role):
    plan = ready_plan(people, name)
    client = people(name)
    if client.me["role"] != role:
        pytest.fail(f"demo data changed: {name} is {client.me['role']}")
    res = client.post(f"/api/transfers/{plan}/verify", json=NOTE)
    assert res.status_code == 403, res.text
    assert state(database, plan) == ("Ready for verification", None)


def test_request_body_cannot_get_around_the_rule(people, database):
    plan = ready_plan(people, "dana")
    res = people("dana").post(
        f"/api/transfers/{plan}/verify",
        json={**NOTE, "successorId": "u-samira", "successor_id": "u-samira", "userId": "u-marcus", "verifiedBy": "u-marcus"},
    )
    assert res.status_code == 403
    assert state(database, plan) == ("Ready for verification", None)


def test_promotion_after_assignment_does_not_help(people, database):
    plan = ready_plan(people, "samira")
    assert people("priya").patch("/api/users/u-samira", json={"role": "Admin"}).status_code == 200
    assert people("samira").post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 403
    assert state(database, plan)[0] == "Ready for verification"


@pytest.mark.parametrize("approver", ["dana", "marcus", "priya"])
def test_independent_approval_still_works_and_is_recorded(people, database, approver):
    plan = ready_plan(people, "samira")
    res = people(approver).post(f"/api/transfers/{plan}/verify", json=NOTE)
    assert res.status_code == 201 and res.json()["status"] == "Verified"
    assert state(database, plan) == ("Verified", f"u-{approver}")
    actor, detail = database("SELECT actor_id, detail FROM audit_events WHERE action = 'Successor verified' ORDER BY created_at DESC LIMIT 1")[0]
    assert actor == f"u-{approver}"
    assert people(approver).me["name"] in detail


def test_a_manager_who_is_successor_can_be_approved_by_someone_else(people, database):
    plan = ready_plan(people, "dana")
    assert people("marcus").post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 201
    assert state(database, plan) == ("Verified", "u-marcus")


@pytest.mark.parametrize("name", ["theo", "ari", "helen"])
def test_unauthorized_roles_cannot_approve(people, database, name):
    plan = ready_plan(people, "samira")
    assert people(name).post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 403
    assert state(database, plan)[0] == "Ready for verification"


def test_another_organization_cannot_approve(people, database):
    plan = ready_plan(people, "samira")
    assert people("gwen").post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 404
    assert people(None).post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 401
    assert state(database, plan)[0] == "Ready for verification"


def test_the_recorded_approver_cannot_be_overwritten(people, database):
    plan = ready_plan(people, "samira")
    assert people("marcus").post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 201
    assert people("dana").post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 409
    assert state(database, plan) == ("Verified", "u-marcus")


def test_cannot_approve_when_the_successor_was_removed(people, database):
    plan = ready_plan(people, "samira")
    assert people("priya").delete("/api/users/u-samira").status_code == 200
    assert people("marcus").post(f"/api/transfers/{plan}/verify", json=NOTE).status_code == 409
