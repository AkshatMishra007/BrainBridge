"""Writing, editing, filing and re-checking knowledge."""
import pytest

DRAFT = {"title": "Closing the monthly books", "area": "Finance operations", "description": "How the books are closed at the end of each month.",
         "steps": ["Freeze postings", "Reconcile the ledger"], "contacts": ["Maya in Finance"]}


def create(person, **changes):
    res = person.post("/api/knowledge", json={**DRAFT, **changes})
    assert res.status_code == 201, res.text
    return res.json()


def edit(person, item, **changes):
    return person.patch(f"/api/knowledge/{item['id']}", json={"decision": "edit", **changes})


def test_written_by_hand_reviewed_and_answered(people):
    maya, marcus = people("maya"), people("marcus")
    k = create(maya)
    assert (k["status"], k["owner"], k["source"], k["coverage"], len(k["versions"])) == ("Draft", "Maya Chen", "Manual entry", 75, 1)
    assert maya.patch(f"/api/knowledge/{k['id']}", json={"decision": "submit"}).json()["status"] == "Review"
    assert maya.patch(f"/api/knowledge/{k['id']}", json={"decision": "approve"}).status_code == 403
    assert marcus.patch(f"/api/knowledge/{k['id']}", json={"decision": "approve"}).json()["status"] == "Verified"
    answer = people("theo").post("/api/assistant/ask", json={"question": "How do we close the monthly books?"}).json()
    assert answer["citations"][0]["id"] == k["id"] and "Freeze postings" in answer["answer"]


@pytest.mark.parametrize("wrong", [{"title": "x"}, {"area": " "}, {"description": "too short"}, {"type": "Poem"}, {"confidentiality": "Secret"},
                                   {"steps": "one"}, {"steps": ["x" * 1001]}, {"steps": ["x"] * 51}, {"title": None}])
def test_wrong_input_is_refused(people, wrong):
    assert people("maya").post("/api/knowledge", json={**DRAFT, **wrong}).status_code == 422


def test_only_reviewers_write_for_somebody_else(people):
    assert people("theo").post("/api/knowledge", json={**DRAFT, "ownerId": "u-maya"}).status_code == 403
    assert create(people("dana"), ownerId="u-maya")["owner"] == "Maya Chen"
    assert people("dana").post("/api/knowledge", json={**DRAFT, "ownerId": "u-omar"}).status_code == 422  # another workspace


def test_restricted_from_the_start(people):
    k = create(people("maya"), confidentiality="Restricted", title="Bonus pool calculation")
    assert people("theo").get(f"/api/knowledge/{k['id']}").status_code == 404
    assert "Bonus pool" not in people("theo").get("/api/activity").text
    assert people("marcus").get(f"/api/knowledge/{k['id']}").status_code == 200


def test_restricting_takes_effect_everywhere_and_only_reviewers_lift_it(people):
    maya, theo = people("maya"), people("theo")
    k = create(maya, title="Quarterly dividend plan")
    assert "dividend" in theo.get("/api/activity").text
    assert edit(maya, k, confidentiality="Restricted").json()["status"] == "Draft"
    assert "dividend" not in theo.get("/api/activity").text and "dividend" not in theo.get("/api/knowledge").text
    assert edit(maya, k, confidentiality="Internal").status_code == 403
    assert edit(people("marcus"), k, confidentiality="Internal").json()["confidentiality"] == "Internal"
    assert theo.get(f"/api/knowledge/{k['id']}").status_code == 200


def test_an_owner_cannot_hide_a_colleagues_document(people):
    maya, theo = people("maya"), people("theo")
    doc = theo.post("/api/documents", json={"name": "shared.txt", "text": "Used by both of us for the ledger."}).json()
    k = create(maya)
    people("dana").patch(f"/api/documents/{doc['id']}", json={"link": k["id"]})
    assert edit(maya, k, confidentiality="Restricted").status_code == 403
    assert theo.get(f"/api/documents/{doc['id']}").status_code == 200


def test_filing_changes_keep_the_verification_and_content_changes_do_not(people):
    marcus = people("marcus")
    k = marcus.get("/api/knowledge/k-1").json()
    same = edit(marcus, k, title=k["title"], description=k["description"], steps=k["steps"], area="Treasury", type="SOP").json()
    assert (same["status"], same["area"], same["type"], len(same["versions"])) == ("Verified", "Treasury", "SOP", len(k["versions"]))
    changed = edit(marcus, k, contacts=["Somebody new"]).json()
    assert (changed["status"], changed["contacts"], len(changed["versions"])) == ("Review", ["Somebody new"], len(k["versions"]) + 1)


def test_versions_can_be_read(people):
    maya = people("maya")
    k = create(maya)
    edit(maya, k, title="Closing the yearly books", steps=["Only this"])
    first, second = (maya.get(f"/api/knowledge/{k['id']}/versions/{n}").json() for n in (1, 2))
    assert (first["title"], first["steps"]) == (DRAFT["title"], DRAFT["steps"]) and (second["title"], second["steps"]) == ("Closing the yearly books", ["Only this"])
    assert maya.get(f"/api/knowledge/{k['id']}/versions/3").status_code == 404
    assert people("theo").get("/api/knowledge/k-9/versions/1").status_code == 404 and people("omar").get("/api/knowledge/k-1/versions/1").status_code == 404


def test_two_people_editing_do_not_overwrite_each_other(people):
    k = create(people("maya"))
    assert edit(people("dana"), k, baseVersion=1, steps=["Dana's step"]).status_code == 200
    assert edit(people("maya"), k, baseVersion=1, steps=["Maya's step"]).status_code == 409
    assert people("maya").get(f"/api/knowledge/{k['id']}").json()["steps"] == ["Dana's step"]


def test_a_new_owner(people):
    k = create(people("maya"))
    assert edit(people("maya"), k, ownerId="u-theo").status_code == 403
    assert edit(people("dana"), k, ownerId="u-omar").status_code == 422
    assert edit(people("dana"), k, ownerId="u-theo").json()["owner"] == "Theo Brooks"
    assert edit(people("theo"), k, gaps=[]).status_code == 200


def test_nobody_verifies_their_own_words_by_giving_them_away(people):
    marcus = people("marcus")
    for k in (create(marcus), create(marcus, ownerId="u-theo")):
        assert k["authorId"] == "u-marcus"
        edit(marcus, k, ownerId="u-theo", steps=["Changed"])
        res = marcus.patch(f"/api/knowledge/{k['id']}", json={"decision": "approve"})
        assert res.status_code == 403 and "wrote" in res.json()["error"]
        assert people("dana").patch(f"/api/knowledge/{k['id']}", json={"decision": "approve"}).status_code == 200


def test_filters_and_pages(people):
    dana = people("dana")
    everything = dana.get("/api/knowledge")
    ids = [k["id"] for k in everything.json()]
    pages = [dana.get(f"/api/knowledge?limit=3&offset={n}") for n in range(0, len(ids) + 3, 3)]
    assert [k["id"] for p in pages for k in p.json()] == ids and {p.headers["x-total-count"] for p in pages} == {str(len(ids))}
    assert {k["area"] for k in dana.get("/api/knowledge?area=Payments platform").json()} == {"Payments platform"}
    assert {k["type"] for k in dana.get("/api/knowledge?type=SOP").json()} == {"SOP"}
    assert {k["ownerId"] for k in people("theo").get("/api/knowledge?owner=me").json()} == {"u-theo"}
    # the number of matches says nothing about a Restricted item
    assert people("theo").get("/api/knowledge?type=SOP").headers["x-total-count"] != dana.get("/api/knowledge?type=SOP").headers["x-total-count"]
    assert "x-total-count" in people("theo").get("/api/knowledge?query=payroll export").headers
    assert people("theo").get("/api/knowledge?query=payroll export").headers["x-total-count"] == "0"


def test_overdue_reviews(people, database):
    database("UPDATE knowledge_items SET review_date = now() - interval '1 day' WHERE id = 'k-1'")
    marcus = people("marcus")
    k = marcus.get("/api/knowledge/k-1").json()
    assert k["reviewOverdue"] and k["status"] == "Verified"
    assert [x["id"] for x in marcus.get("/api/knowledge?overdue=true").json()] == ["k-1", "k-7"]  # k-7 is overdue in the demo data
    assert "due to be checked again" in marcus.get("/api/tasks").text and k["title"] in people("maya").get("/api/tasks").text
    answer = people("theo").post("/api/assistant/ask", json={"question": "How does payment reconciliation work?"}).json()["answer"]
    assert "review was due on" in answer
    again = marcus.patch("/api/knowledge/k-1", json={"decision": "approve"}).json()
    assert again["status"] == "Verified" and not again["reviewOverdue"]
    assert marcus.patch("/api/knowledge/k-1", json={"decision": "approve"}).status_code == 409  # nothing to confirm any more


def test_ids_made_at_the_same_moment_differ(app):
    from app.common import new_id

    assert len({new_id("k") for _ in range(100_000)}) == 100_000


def test_areas_do_not_name_what_is_hidden(people):
    create(people("maya"), area="Project Falcon", confidentiality="Restricted")
    assert "Project Falcon" in people("maya").get("/api/areas").json() and "Project Falcon" not in people("theo").get("/api/areas").json()
