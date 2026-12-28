"""Corrections asked for in the review of the third patch. The attacks below worked before."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import PASSWORD, Client
from fastapi.testclient import TestClient
from test_document_retrieval import ask, upload
from test_login_hosted import clean_attempts, hosted, login, sign  # noqa: F401  (fixtures)
from test_restricted_titles import GAP, gap, plan, restart, tasks_for  # noqa: F401  (fixtures)

OUTSIDERS = ["samira", "theo", "helen"]  # Successor, Employee, HR
MAY_CHANGE_K1 = ["maya", "marcus", "dana", "priya"]  # owner, Reviewer, Manager, Admin
STRONG = "s" * 40


# ------------------------------------------------------------------ 1. evidence links


def change(people, who, doc, **body):
    return people(who).patch(f"/api/documents/{doc['id']}", json=body)


def linked(people, doc):
    return {x["id"] for x in people("marcus").get(f"/api/documents/{doc['id']}").json()["linked"]}


@pytest.mark.parametrize("who", OUTSIDERS)
def test_others_cannot_change_the_evidence_of_an_item(people, who):
    doc = upload(people("theo"))  # Theo uploaded it, which gives him no say over Maya's item either
    assert change(people, who, doc, link="k-1").status_code == 403
    assert change(people, "maya", doc, link="k-1").status_code == 200
    assert people(who).get(f"/api/documents/{doc['id']}").status_code == 200  # may read it
    assert change(people, who, doc, unlink="k-1").status_code == 403
    assert change(people, who, doc, unlink="k-1", link="k-1").status_code == 403
    assert linked(people, doc) == {"k-1"}


@pytest.mark.parametrize("who", OUTSIDERS)
def test_uploading_straight_onto_someone_elses_item_is_refused_and_stores_nothing(people, database, who):
    before = database("SELECT count(*) FROM documents")
    res = people(who).post("/api/documents", json={"name": "a.txt", "text": "hello", "knowledgeId": "k-1"})
    assert res.status_code == 403
    assert database("SELECT count(*) FROM documents") == before


@pytest.mark.parametrize("who", MAY_CHANGE_K1)
def test_owner_and_reviewing_roles_can_link_and_unlink(people, who):
    doc = upload(people("theo"))
    assert change(people, who, doc, link="k-1").json()["linkedItems"] == 1
    assert change(people, who, doc, unlink="k-1").json()["linkedItems"] == 0


def test_an_employee_manages_the_evidence_of_their_own_item(people):
    doc = upload(people("dana"))
    assert change(people, "theo", doc, link="k-2").status_code == 200
    assert change(people, "theo", doc, unlink="k-2").status_code == 200


def test_several_links_are_checked_one_by_one(people):
    """Linked to Theo's item and Maya's item: each of them controls only their own link."""
    doc = upload(people("dana"))
    change(people, "dana", doc, link="k-1")
    change(people, "dana", doc, link="k-2")
    assert change(people, "theo", doc, unlink="k-1").status_code == 403
    assert change(people, "maya", doc, unlink="k-2").status_code == 403
    assert change(people, "theo", doc, unlink="k-2").status_code == 200
    assert linked(people, doc) == {"k-1"}


def test_a_document_that_also_supports_a_restricted_item(people):
    """Theo owns k-2 but may not know about k-9, so to him the document does not exist, whatever he asks for."""
    doc = upload(people("dana"))
    change(people, "dana", doc, link="k-2")
    change(people, "dana", doc, link="k-9")
    for body in ({"unlink": "k-9"}, {"unlink": "k-2"}, {"link": "k-2"}, {"unlink": "k-nothing"}):
        assert change(people, "theo", doc, **body).json() == {"error": "Document not found"}
    assert linked(people, doc) == {"k-2", "k-9"}
    assert change(people, "maya", doc, unlink="k-9").status_code == 200  # her own item
    assert change(people, "theo", doc, unlink="k-2").status_code == 200


def test_asking_about_a_hidden_item_gives_the_same_answer_as_one_that_does_not_exist(people):
    doc = upload(people("theo"))
    for key in ("link", "unlink"):
        assert change(people, "theo", doc, **{key: "k-9"}).json() == change(people, "theo", doc, **{key: "k-nothing"}).json()
    one, other = (people("theo").post("/api/documents", json={"name": "a.txt", "text": "x", "knowledgeId": k}) for k in ("k-9", "k-nothing"))
    assert (one.status_code, one.text) == (other.status_code, other.text) and one.status_code == 404


def test_deleting_or_hiding_a_file_is_not_a_way_around_the_rule(people, database):
    """Both would take the evidence away from Maya's item."""
    doc = upload(people("theo"))
    change(people, "maya", doc, link="k-1")
    assert people("theo").delete(f"/api/documents/{doc['id']}").status_code == 403
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE id = 'k-2'")  # Theo's own item
    assert change(people, "theo", doc, link="k-2").status_code == 403
    assert linked(people, doc) == {"k-1"}
    change(people, "maya", doc, unlink="k-1")
    assert change(people, "theo", doc, link="k-2").status_code == 200  # his file, used by nobody else
    assert people("theo").delete(f"/api/documents/{doc['id']}").status_code == 200


def test_an_owner_cannot_hide_a_colleagues_file_in_their_restricted_item(people):
    doc = upload(people("theo"))
    assert change(people, "maya", doc, link="k-9").status_code == 403
    assert people("theo").get(f"/api/documents/{doc['id']}").status_code == 200
    assert change(people, "marcus", doc, link="k-9").status_code == 200


def test_only_the_uploader_or_a_reviewing_role_changes_the_area_of_a_file(people):
    doc = upload(people("theo"))
    assert [change(people, w, doc, area="Moved").status_code for w in ("samira", "maya", "theo", "marcus")] == [403, 403, 200, 200]


def test_other_organizations_stay_out(people):
    doc = upload(people("theo"))
    assert change(people, "gwen", doc, unlink="k-1").status_code == 404
    assert change(people, "dana", doc, link="k-g1").status_code == 404


# ------------------------------------------------------------------ 2. AUTH_SECRET


@pytest.fixture()
def env(app, monkeypatch):
    for key in ("AUTH_SECRET", "BLOB_READ_WRITE_TOKEN", "VERCEL", "NODE_ENV", "PGHOST", "PGHOSTADDR"):
        monkeypatch.delenv(key, raising=False)
    return lambda **values: [monkeypatch.setenv(k, v) for k, v in values.items()]


LOCAL = "postgresql://u:p@localhost:5432/db"
PRODUCTION = [{"VERCEL": "1"}, {"NODE_ENV": "production", "DATABASE_URL": LOCAL}, {"NODE_ENV": " Production "},
              {"NODE_ENV": "production", "DATABASE_URL": "postgresql://u:p@db.hosted.example/db"},
              {"NODE_ENV": "development", "DATABASE_URL": "postgresql://u:p@db.hosted.example/db"}, {"DATABASE_URL": "postgresql://u:p@db.hosted.example/db"}, {"DATABASE_URL": "hostaddr=10.1.2.3 dbname=x"},
              {"DATABASE_URL": "postgresql:///x", "PGHOST": "db.hosted.example"}]
WEAK = [{}, {"AUTH_SECRET": "qz9"}, {"AUTH_SECRET": "s" * 31}, {"AUTH_SECRET": " " * 40}, {"AUTH_SECRET": "brainbridge-local-dev-secret"},
        {"AUTH_SECRET": "short-one", "BLOB_READ_WRITE_TOKEN": "b" * 60}, {"BLOB_READ_WRITE_TOKEN": "tiny"}]


@pytest.mark.parametrize("where", PRODUCTION)
@pytest.mark.parametrize("weak", WEAK)
def test_weak_production_secrets_neither_sign_nor_validate(env, where, weak):
    from app import security

    env(**weak)
    try:
        token = security.create_session_token("u-priya")  # as an attacker on their own machine would
    except security.ConfigurationError:  # the test database itself is not on this machine
        token = "u-priya.9999999999999.x"
    env(**where)
    for use in (lambda: security.create_session_token("u-priya"), lambda: security.read_session_token(token),
                lambda: security.create_device_token("a@b.cd"), lambda: security.keyed_hash("login", "x")):
        with pytest.raises(security.ConfigurationError, match="Set AUTH_SECRET in the API's environment") as e:
            use()
        assert not any(v.strip() and v in str(e.value) for v in weak.values())  # names the setting, not its value


@pytest.mark.parametrize("where", PRODUCTION)
def test_strong_and_legacy_secrets_work_in_production(env, where):
    from app import security

    env(BLOB_READ_WRITE_TOKEN="vercel_blob_" + "b" * 40)
    old = security.create_session_token("u-priya")
    env(**where)
    assert security.read_session_token(old) == "u-priya"  # deployments that never set AUTH_SECRET keep their sessions
    env(AUTH_SECRET=STRONG)
    assert security.read_session_token(security.create_session_token("u-priya")) == "u-priya"
    assert security.read_session_token(old) is None


@pytest.mark.parametrize("weak", [{}, {"AUTH_SECRET": "x"}])
@pytest.mark.parametrize("node_env", [{}, {"NODE_ENV": "development"}, {"NODE_ENV": "test"}, {"NODE_ENV": ""}])
def test_local_development_accepts_what_production_refuses(env, weak, node_env):
    from app import security

    env(DATABASE_URL=LOCAL, **weak, **node_env)
    assert security.read_session_token(security.create_session_token("u-priya")) == "u-priya"


def test_a_short_blob_token_is_refused_everywhere_as_in_the_website(env):
    from app import security

    env(DATABASE_URL=LOCAL, BLOB_READ_WRITE_TOKEN="tiny")
    with pytest.raises(security.ConfigurationError, match="BLOB_READ_WRITE_TOKEN is too short"):
        security.create_session_token("u-priya")


def test_a_wrongly_configured_server_stops_before_it_touches_the_database(env, monkeypatch):
    from app import db, security

    env(VERCEL="1", AUTH_SECRET="x")
    monkeypatch.setattr(db, "_ready", False)
    monkeypatch.setattr(db, "connect", lambda: pytest.fail("connected"))
    with pytest.raises(security.ConfigurationError):
        db.ensure_ready()


def test_requests_get_a_clear_error_and_the_log_names_the_setting(app, env, caplog):
    """For hosts that do not run start-up events, such as serverless ones."""
    env(VERCEL="1", AUTH_SECRET="hunter2")
    http = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    for res in (http.post("/api/auth/login", json={"email": "priya@acme.test", "password": PASSWORD}),
                http.get("/api/session", cookies={"bb_session": "u-priya.9999999999999.x"})):
        assert res.status_code == 503 and "set-cookie" not in res.headers and "AUTH_SECRET" not in res.text
    assert "AUTH_SECRET is too short" in caplog.text and "hunter2" not in caplog.text


# ------------------------------------------------------------------ 3. what Restricted items reveal

PAGES = ["/api/users", "/api/org", "/api/documents", "/api/interviews", "/api/transfers", "/api/risks", "/api/dashboard/summary", "/api/activity",
         "/api/tasks", "/api/areas",
         "/api/healthz", *(f"/api/knowledge?status={s}" for s in ("All", "Draft", "Review", "Verified", "Outdated", "Archived", "Rejected"))]


def seen_by_outsiders(people):
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in ("id", "time", "updatedAt", "timestamp")}
        return [clean(v) for v in x] if isinstance(x, list) else x

    pages = {(who, path): clean(people(who).get(path).json()) for who in OUTSIDERS for path in PAGES}
    for who in OUTSIDERS:
        answer = ask(people(who), "How do payroll export credentials rotate?")
        pages[who, "ask"] = {k: clean(v) for k, v in answer.items() if k not in ("retrieval", "id")} | {"n": len(answer["retrieval"]["semantic"])}
    return pages


@pytest.mark.parametrize("area", ["Finance operations", "Project Falcon"], ids=["with ordinary items", "only Restricted items"])
def test_a_workspace_with_a_restricted_item_looks_the_same_as_one_without_it(people, database, area):
    """Builds the same workspace twice, without and with the item, and compares everything outsiders can read."""
    def make_plan():
        res = people("dana").post("/api/transfers", json={"title": "Backup", "ownerId": "u-maya", "successorId": "u-samira", "area": area})
        return res.json()

    database("DELETE FROM knowledge_items WHERE id = 'k-9'")
    make_plan()
    without = seen_by_outsiders(people)

    people("priya").post("/api/admin/reset")
    database("UPDATE knowledge_items SET gaps = %s::jsonb, area = %s WHERE id = 'k-9'", (json.dumps([GAP]), area))
    t = make_plan()
    study = next(x for x in t["tasks"] if "Payroll" in x["title"])
    people("dana").patch(f"/api/transfers/{t['id']}/tasks/{study['id']}", json={"status": "Completed"})
    for decision in ("mark_outdated", "submit", "approve", "archive", "restore"):
        people("marcus").patch("/api/knowledge/k-9", json={"decision": decision})
    upload(people("maya"), "vault.txt", knowledgeId="k-9")
    assert len(t["tasks"]) == len(without["samira", "/api/transfers"][0]["tasks"]) + 2  # the Manager sees both extra tasks

    now = seen_by_outsiders(people)
    now_asked = {k: v for k, v in now.items() if k[1] == "/api/activity"}
    for (who, path), page in without.items():
        if path == "/api/activity":  # the questions asked above are ordinary events
            page = [e for e in page if e["title"] != "Assistant query"]
            assert [e for e in now_asked[who, path] if e["title"] != "Assistant query"] == page, who
        else:
            assert now[who, path] == page, (who, path)


def finish(people, who, t, tasks):
    for x in tasks:
        res = people(who).patch(f"/api/transfers/{t['id']}/tasks/{x['id']}", json={"status": "Completed"})
        assert res.status_code == 200, res.text
    return res.json()


def test_progress_and_status_fit_what_each_person_sees(people):
    t = plan(people)
    hidden = [x for x in t["tasks"] if x.get("hiddenFromSuccessor")]
    assert len(t["tasks"]) == 5 and len(hidden) == 2  # the item and its gap, marked for those who may see them
    mine = tasks_for(people("samira"), t["id"])
    assert len(mine) == 3 and not any("hiddenFromSuccessor" in x for x in mine)

    after = finish(people, "samira", t, mine)
    assert (after["status"], after["progress"], after["completedTasks"], after["taskCount"]) == ("Ready for verification", 100, 3, 3)
    full = next(x for x in people("marcus").get("/api/transfers").json() if x["id"] == t["id"])
    assert (full["status"], full["progress"], full["taskCount"]) == ("In Progress", 60, 5)
    assert people("marcus").post(f"/api/transfers/{t['id']}/verify", json={"note": "ok"}).status_code == 409  # not finished yet

    assert finish(people, "maya", t, hidden)["status"] == "Ready for verification"  # the owner completes the rest
    assert people("marcus").post(f"/api/transfers/{t['id']}/verify", json={"note": "ok"}).json()["status"] == "Verified"
    assert next(x for x in people("samira").get("/api/transfers").json() if x["id"] == t["id"])["status"] == "Verified"


def test_work_on_a_hidden_task_does_not_show(people):
    t = plan(people)
    hidden = next(x for x in t["tasks"] if x.get("hiddenFromSuccessor"))
    people("maya").patch(f"/api/transfers/{t['id']}/tasks/{hidden['id']}", json={"status": "In Progress"})
    shown = next(x for x in people("samira").get("/api/transfers").json() if x["id"] == t["id"])
    assert (shown["status"], shown["progress"]) == ("Planned", 0)
    risk = next(r for r in people("samira").get("/api/risks").json() if r["area"] == "Finance operations")
    assert '"Finance backup" is planned' in " ".join(risk["reasons"])
    by_id, made_up = (people("samira").patch(f"/api/transfers/{t['id']}/tasks/{i}", json={"status": "Completed"}) for i in (hidden["id"], "tt-none"))
    assert (by_id.status_code, by_id.text) == (made_up.status_code, made_up.text) and by_id.status_code == 404


def test_an_area_with_only_restricted_items(people, database):
    database("UPDATE knowledge_items SET confidentiality = 'Restricted' WHERE area = 'Finance operations'")
    t = plan(people)
    assert [x["title"].split(" ")[0] for x in tasks_for(people("samira"), t["id"])] == ["Kick-off:", "Samira"]  # like an empty area
    assert len(tasks_for(people("maya"), t["id"])) == 5


def test_tasks_come_and_go_with_the_confidentiality_of_their_item(people, database):
    t = plan(people)
    counts = []
    for level in ("Internal", "Restricted", "Internal"):
        database("UPDATE knowledge_items SET confidentiality = %s WHERE id = 'k-1'", (level,))
        shown = next(x for x in people("samira").get("/api/transfers").json() if x["id"] == t["id"])
        assert shown["taskCount"] == len(shown["tasks"])
        counts.append(len(shown["tasks"]))
    assert counts == [3, 2, 3]


def test_plans_from_before_this_change(people, database, restart):  # noqa: F811
    t = plan(people)
    database("ALTER TABLE transfer_tasks DROP COLUMN knowledge_item_id")
    restart()
    shown = next(x for x in people("samira").get("/api/transfers").json() if x["id"] == t["id"])
    assert shown["taskCount"] == 3 and "estricted" not in json.dumps(shown)
    assert len(tasks_for(people("dana"), t["id"])) == 5


def test_restricted_items_do_not_push_ordinary_ones_out_of_a_plan(people, database):
    """A plan covers the first four items. A missing fourth would show that something else took its place."""
    for n in range(6):
        database(
            """INSERT INTO knowledge_items (id, organization_id, title, type, area, owner_id, status, confidentiality, coverage, description, source, created_at)
               SELECT 'k-x' || %s, organization_id, 'Ordinary ' || %s, type, area, owner_id, status, 'Internal', coverage, description, source, now()
               FROM knowledge_items WHERE id = 'k-1'""", (n, n))
    t = plan(people)
    study = [x for x in tasks_for(people("samira"), t["id"]) if x["title"].startswith("Study")]
    assert len(study) == 4 and any("Payroll" in x["title"] for x in t["tasks"])


def test_planning_by_hr_does_not_reveal_the_area_of_a_restricted_item(people, database):
    database("UPDATE knowledge_items SET owner_id = 'u-nina', area = 'Project Falcon' WHERE id = 'k-9'")
    database("UPDATE knowledge_items SET owner_id = 'u-maya' WHERE owner_id = 'u-nina' AND id <> 'k-9'")
    body = {"ownerId": "u-nina", "successorId": "u-samira"}
    assert "Falcon" not in people("helen").post("/api/transfers", json=body).text
    assert "Falcon" in people("dana").post("/api/transfers", json=body).text


def test_the_feed_is_not_shorter_when_events_are_left_out(people, database):
    for n in range(40):
        database("INSERT INTO audit_events (id, organization_id, action, detail, template, refs) VALUES (%s, 'org-acme', 'Role changed', 'x', 'x', '[]')", (f"a-n{n}",))
    for _ in range(60):  # 120 newer events about the hidden item
        for decision in ("mark_outdated", "approve"):
            assert people("marcus").patch("/api/knowledge/k-9", json={"decision": decision}).status_code == 200
    assert len(people("samira").get("/api/activity").json()) == len(people("marcus").get("/api/activity").json()) == 15


# ------------------------------------------------------------------ 4. replaying a signed visitor address

VICTIM, ATTACKER = "203.0.113.7", "192.0.2.66"


def attempt(app, header, email="nina@acme.test", password="wrong-password", caller=ATTACKER):
    return login(app, email, password, x_forwarded_for=caller, x_bb_visitor=header).status_code


def test_a_captured_header_cannot_use_up_the_visitors_attempts(app, hosted):  # noqa: F811
    """Before: 50 replays paused every new browser at the visitor's address."""
    captured = sign(VICTIM)
    assert attempt(app, captured) == 401
    codes = [attempt(app, captured, f"person{n}@acme.test") for n in range(55)]
    assert codes[:50] == [401] * 50 and set(codes[50:]) == {429}  # paused under the attacker's own address
    assert attempt(app, sign(VICTIM), password=PASSWORD) == 200


def test_a_captured_header_cannot_pause_one_account_for_the_visitor(app, hosted):  # noqa: F811
    captured = sign(VICTIM)
    assert [attempt(app, captured) for _ in range(9)][-1] == 429
    assert attempt(app, sign(VICTIM), password=PASSWORD) == 200


def test_captured_headers_do_not_give_an_attacker_more_guesses(app, hosted):  # noqa: F811
    captured = [sign(f"198.51.100.{n}") for n in range(3)]
    for header in captured:
        attempt(app, header, "someone@else.test")
    codes = [attempt(app, captured[n % 3]) for n in range(9)]
    assert codes == [401] * 5 + [429] * 4


def test_a_header_counts_once_even_when_copies_arrive_together(app, hosted, database):  # noqa: F811
    from app import login_guard

    captured = sign(VICTIM)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: attempt(app, captured, f"p{n}@acme.test"), range(8)))
    count = lambda ip: database("SELECT attempts FROM login_attempts WHERE key = %s", (login_guard._key("address", ip),))[0][0]  # noqa: E731
    assert (count(VICTIM), count(ATTACKER)) == (1, 7)


def test_real_requests_in_the_same_second_are_all_accepted(app, hosted, database):  # noqa: F811
    from app import login_guard

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda n: attempt(app, sign(VICTIM), f"p{n}@acme.test"), range(20)))
    assert codes == [401] * 20
    assert database("SELECT attempts FROM login_attempts WHERE key = %s", (login_guard._key("address", VICTIM),)) == [(20,)]


def test_the_signature_is_bound_to_the_sign_in_request(app, hosted, database):  # noqa: F811
    """Signed for something else, or in the format used before, it is ignored."""
    import hashlib
    import hmac

    from app import login_guard
    from test_login_hosted import SECRET

    mac = lambda text: hmac.new(SECRET.encode(), text.encode(), hashlib.sha256).hexdigest()  # noqa: E731
    p, old = f"{int(time.time())}|{VICTIM}|nonce", f"{int(time.time())}|{VICTIM}"
    for header in (f"{p}|{mac('GET /api/session|' + p)}", f"{p}|{mac(p)}", f"{old}|{mac(old)}", re.sub("nonce", "other", sign(VICTIM))[:-1] + "z"):
        attempt(app, header)
    assert not database("SELECT 1 FROM login_attempts WHERE key = %s", (login_guard._key("address", VICTIM),))
