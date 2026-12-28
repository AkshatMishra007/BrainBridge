"""The journeys of a new organization, in a real browser against the running website, API and database.

Needs an API with an EMPTY database, the website and a mail folder. See step 4 of tests/README.md. Skipped without BASE_URL.
The tests build on each other and run in order. A page error, a console error or a 5xx answer anywhere fails the last test.
"""
from __future__ import annotations

import base64
import io
import os
import re
import sys
import time
import zipfile
from pathlib import Path

import pytest

BASE = os.environ.get("BASE_URL", "").rstrip("/")
MAIL = Path(os.environ.get("MAIL_OUTBOX", "/tmp/bb-mail"))
SHOTS = os.environ.get("SCREENSHOTS")
pytestmark = pytest.mark.skipif(not BASE, reason="set BASE_URL, see step 4 of tests/README.md")
pytest.importorskip("playwright", reason="pip install playwright && playwright install chromium")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "product"))
from make_pdf import pdf_with_encoded_text  # noqa: E402

PASSWORD = "orchard-lamp-42"
RUN = f"{int(time.time()) % 1_000_000}"
ANSWERS = [
    "The dye mixing starts whenever a new order arrives, because the shade has to match the sample card of the customer.",
    "First I weigh the indigo powder, then I heat the vat to 55 degrees, next I stir for ten minutes, and finally I dip a test strip.",
    "If the strip comes out green the vat is exhausted. Then I stop and add hydrosulphite instead of more indigo.",
    "I call Farid in the laboratory when the shade is still wrong after two corrections.",
    "The recipe sheet is in the lab system and the scale is connected to the vat console.",
]


class Person:
    def __init__(self, browser, problems, name, email, address):
        self.name, self.email = name, email
        context = browser.new_context(viewport={"width": 1280, "height": 900}, extra_http_headers={"x-forwarded-for": address}, accept_downloads=True)
        self.page = page = context.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda e: problems.append(f"{name}: {e}"))
        page.on("response", lambda r: r.status >= 500 and problems.append(f"{name}: {r.status} {r.url}"))
        # The browser itself reports every refused request; the tests provoke some of those on purpose.
        page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and problems.append(f"{name}: {m.text}"))
        page.on("dialog", lambda d: d.accept())

    def __getattr__(self, key):  # goto, locator, get_by_text ...
        return getattr(self.page, key)

    def open(self, path):
        self.page.goto(BASE + path)
        return self.page

    def el(self, test_id):
        return self.page.get_by_test_id(test_id)

    def fill(self, **fields):
        for test_id, value in fields.items():
            self.el(test_id.replace("_", "-")).fill(value)

    def api(self, method, path, body=None):
        """The same session without the page, to check that the server refuses what the page does not offer."""
        return self.page.evaluate(
            """async ([method, path, body]) => { const r = await fetch(path, { method, headers: body ? {'content-type': 'application/json'} : {}, body: body && JSON.stringify(body) });
               return { status: r.status, body: await r.json().catch(() => null) }; }""", [method, path, body])

    def shot(self, name):
        if SHOTS:
            self.page.wait_for_timeout(600)
            self.page.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)


def link(address, page):
    """The newest link for this page that was emailed to the address."""
    for _ in range(50):
        found = [t for t in (f.read_text(encoding="utf8") for f in sorted(MAIL.glob("*.txt"))) if t.startswith(f"To: {address}\n") and f"/{page}#" in t]
        if found:
            return BASE + re.search(rf"/{page}#token=[\w-]+", found[-1]).group(0)
        time.sleep(0.2)
    raise AssertionError(f"no /{page} link for {address}")


@pytest.fixture(scope="module")
def world():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, problems, people = p.chromium.launch(), [], {}

        def person(key, name=None, address=None):
            if key not in people:
                people[key] = Person(browser, problems, name or key, f"{key}{RUN}@looms.example", address or f"198.51.100.{len(people) + 10}")
            return people[key]

        person.problems, person.state = problems, {}
        yield person
        browser.close()


def test_01_a_fresh_environment(world):
    visitor = world("visitor")
    assert visitor.page.request.get(f"{BASE}/api/healthz").json()["status"] == "healthy"
    visitor.open("/knowledge")
    visitor.page.wait_for_url("**/login?next=%2Fknowledge")
    assert visitor.page.request.get(f"{BASE}/api/auth/options").json()["demo"] is False
    demo = visitor.api("POST", "/api/auth/login", {"email": "priya@acme.test", "password": "BrainBridge@2026"})
    assert demo["status"] == 401  # no accounts with a public password
    assert visitor.page.request.get(f"{BASE}/api/docs").status == visitor.page.request.get(f"{BASE}/api/openapi.json").status == 404


def test_02_register_and_confirm(world):
    from playwright.sync_api import expect

    ravi = world("ravi", "Ravi Menon")
    ravi.open("/signup")
    ravi.fill(input_auth_name="Ravi Menon", input_auth_org="Menon Looms", input_auth_email=ravi.email, input_auth_password=PASSWORD)
    ravi.el("button-auth-submit").click()
    ravi.el("panel-check-email").wait_for()
    ravi.page.goto(link(ravi.email, "verify"))
    ravi.fill(input_auth_password=PASSWORD)
    ravi.el("button-auth-submit").click()
    ravi.page.wait_for_url(f"{BASE}/")
    ravi.el("card-onboarding").wait_for()
    expect(ravi.page.get_by_text("Admin · Menon Looms")).to_be_visible(timeout=20_000)
    ravi.shot("01-new-workspace")
    ravi.open("/knowledge")
    ravi.el("empty-knowledge").wait_for()
    for path in ("/risk", "/transfers", "/documents", "/review", "/assistant"):  # empty, not broken
        ravi.open(path)
        ravi.page.locator("h1").wait_for()


def test_03_sign_out_in_and_forgotten_password(world):
    ravi = world("ravi")
    ravi.open("/account")
    ravi.el("button-user-menu").click()
    ravi.el("button-sign-out").click()
    ravi.page.wait_for_url("**/login*")
    ravi.fill(input_auth_email=ravi.email, input_auth_password="wrong password")
    ravi.el("button-auth-submit").click()
    ravi.page.locator("form [role=alert]").wait_for()
    ravi.el("link-forgot").click()
    ravi.fill(input_forgot_email=ravi.email)
    ravi.el("button-forgot").click()
    ravi.el("panel-forgot-sent").wait_for()
    ravi.page.goto(link(ravi.email, "reset"))
    ravi.fill(input_new_password=PASSWORD + "x")
    ravi.el("button-reset").click()
    ravi.page.wait_for_url(f"{BASE}/")
    ravi.open("/account")
    ravi.fill(input_password_current=PASSWORD + "x", input_password_password=PASSWORD, input_password_again=PASSWORD + "typo")
    assert ravi.el("button-change-password").is_disabled()
    ravi.fill(input_password_again=PASSWORD)
    ravi.el("button-change-password").click()
    ravi.page.get_by_text("Your password was changed.").wait_for()


def test_04_invite_the_team(world):
    ravi = world("ravi")
    ravi.open("/admin")
    for key, name, role, team in (("meera", "Meera Iyer", "Reviewer", "Quality"), ("salim", "Salim Khan", "Employee", "Dyeing"), ("tara", "Tara Das", "Successor", "Dyeing"),
                                  ("hema", "Hema Rao", "HR", "People")):
        person = world(key, name)
        ravi.el("button-invite-user").click()
        ravi.fill(input_invite_email=person.email, input_invite_team=team)
        ravi.el("select-invite-role").select_option(role)
        ravi.el("button-submit-invite").click()
        ravi.page.get_by_role("status").filter(has_text=person.email).wait_for()
        person.page.goto(link(person.email, "join"))
        assert "Menon Looms" in person.page.locator("h2", has_text="Join").inner_text() and role in person.el("text-invitation").inner_text()
        person.fill(input_join_name=name, input_new_password=PASSWORD)
        person.el("button-join").click()
        person.page.wait_for_url(f"{BASE}/")
    ravi.open("/admin")
    ravi.page.get_by_text("5 active").wait_for()
    ravi.shot("02-people")


def test_05_write_edit_and_file_knowledge(world):
    salim = world("salim")
    salim.open("/knowledge/new")
    salim.el("button-save-knowledge").click()
    assert "/knowledge/new" in salim.page.url  # the empty form is not sent
    salim.fill(input_knowledge_title="Warp beam replacement", input_knowledge_area="Weaving", input_knowledge_description="How a worn warp beam is replaced without stopping the neighbouring looms.",
               input_knowledge_steps="Lock the loom\nLift out the beam\nSeat the new beam", input_knowledge_contacts="Anil, maintenance")
    salim.el("button-save-knowledge").click()
    salim.page.wait_for_url(re.compile(r"/knowledge/k-"))
    world.state["beam"] = salim.page.url.rsplit("/", 1)[1]
    salim.el("button-edit-knowledge").click()
    salim.fill(input_knowledge_exceptions="On looms 7 to 9 the side frame has to come off first")
    salim.el("button-save-knowledge").click()
    salim.el("text-item-notice").wait_for()
    salim.el("button-version-1").click()
    assert "side frame" not in salim.el("panel-version").inner_text()
    salim.page.keyboard.press("Escape")
    salim.shot("03-knowledge-item")
    salim.el("button-submit-review").click()
    salim.page.get_by_text("Status is now Review").wait_for()
    salim.open("/knowledge")
    salim.fill(input_search_knowledge="warp beam")
    salim.el(f"row-knowledge-{world.state['beam']}").wait_for()
    salim.el("select-knowledge-area").select_option("Weaving")
    salim.fill(input_search_knowledge="nothing like this")
    salim.el("empty-knowledge-filtered").wait_for()


def test_06_upload_a_document_and_link_it(world):
    salim, content = world("salim"), pdf_with_encoded_text("The spare warp beams are kept in rack twelve of the north store.")
    salim.open("/documents")
    salim.el("button-add-document").click()
    salim.fill(input_upload_area="Weaving")
    salim.el("select-upload-link").select_option(label="Warp beam replacement")
    salim.el("input-upload-document").set_input_files({"name": "spares.pdf", "mimeType": "application/pdf", "buffer": content})
    salim.page.get_by_text("can now be searched by the assistant and is linked as evidence").wait_for()
    salim.el("button-close-source-intake").click()
    salim.open(f"/knowledge/{world.state['beam']}")
    salim.el("section-evidence").get_by_text("spares.pdf").click()
    salim.el("text-document-content").get_by_text("rack twelve").wait_for()
    with salim.page.expect_download() as download:
        salim.el("link-download-document").click()
    assert Path(download.value.path()).read_bytes() == content and download.value.suggested_filename == "spares.pdf"
    salim.shot("04-document")
    salim.open("/documents")
    salim.el("button-add-document").click()
    salim.el("input-upload-document").set_input_files({"name": "scan.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 nothing"})
    salim.page.get_by_text("No text could be read").wait_for()


def test_07_an_interview_asked_for_by_hr(world):
    hema, salim = world("hema"), world("salim")
    hema.open("/interview")
    hema.fill(input_interview_area="Dyeing", input_interview_topic="Indigo dye mixing")
    hema.el("select-interview-expert").select_option(label="Salim Khan · Dyeing")
    hema.el("button-begin-interview").click()
    hema.el("list-asked").get_by_text("Indigo dye mixing").wait_for()
    salim.open("/")
    salim.el("card-todo").get_by_text("Interview about Indigo dye mixing").click()
    salim.el("textarea-interview-answer").wait_for()
    salim.fill(textarea_interview_answer=ANSWERS[0])
    salim.el("button-submit-interview-answer").click()
    salim.page.wait_for_function("document.querySelector('[data-testid=textarea-interview-answer]').value === ''")
    salim.page.reload()  # everything so far is on the server
    salim.el("textarea-interview-answer").wait_for()
    for text in ANSWERS[1:]:
        if not salim.el("textarea-interview-answer").count():
            break
        salim.fill(textarea_interview_answer=text)
        salim.el("button-submit-interview-answer").click()
        salim.page.wait_for_function("!document.querySelector('[data-testid=textarea-interview-answer]')?.value")
    if salim.el("button-finish-interview").count():
        salim.el("button-finish-interview").click()
    salim.el("link-open-handover").wait_for()
    assert "indigo" in salim.page.content().lower()
    salim.shot("05-interview-result")
    salim.el("link-open-handover").click()
    salim.page.get_by_text("55 degrees").first.wait_for()
    answer = hema.api("GET", "/api/interviews")["body"]
    world.state["interview"] = answer[0]["id"]
    assert answer[0]["status"] == "Completed" and answer[0]["messages"] == []


def test_08_review(world):
    salim, meera = world("salim"), world("meera")
    dye = next(k for k in meera.api("GET", "/api/knowledge?status=Review")["body"] if k["sourceInterviewId"])
    world.state["dye"] = dye["id"]
    salim.open("/review")
    assert salim.el(f"button-approve-{dye['id']}").is_disabled()
    assert salim.api("PATCH", f"/api/knowledge/{dye['id']}", {"decision": "approve"})["status"] == 403
    meera.open("/review")
    meera.fill(**{f"input-review-note-{dye['id']}": "Please name the spare vat"})
    meera.el(f"button-request-changes-{dye['id']}").click()
    meera.page.get_by_text("is now Draft").wait_for()
    salim.open("/")
    salim.el("card-todo").get_by_text("Please name the spare vat").click()
    salim.el("button-edit-knowledge").click()
    salim.fill(input_knowledge_contacts="Farid in the laboratory\nThe spare vat stands in hall 3")
    salim.el("button-save-knowledge").click()
    salim.el("button-submit-review").click()
    salim.page.get_by_text("Status is now Review").wait_for()
    meera.open("/review")
    meera.shot("06-review-queue")
    for item in (dye["id"], world.state["beam"]):
        meera.el(f"button-approve-{item}").click()
        meera.page.get_by_text("is now Verified").wait_for()
        meera.el("button-dismiss-notice").click()


def test_09_risk(world):
    meera, salim, tara = world("meera"), world("salim"), world("tara")
    meera.open("/risk")
    meera.page.get_by_text("Dyeing").first.wait_for()
    meera.shot("07-risk")
    risk = {r["area"]: r for r in meera.api("GET", "/api/risks")["body"]}
    assert set(risk) == {"Weaving", "Dyeing"} and risk["Dyeing"]["factors"]["backup"] == 100
    world.state["risk"] = risk["Dyeing"]["score"]
    assert {r["area"] for r in salim.api("GET", "/api/risks")["body"]} == {"Weaving", "Dyeing"}  # his own
    assert tara.api("GET", "/api/risks")["body"] == []  # nothing to do with her yet
    tara.open("/risk")
    tara.page.locator("h1").wait_for()


def test_10_transfer(world):
    ravi, tara, meera = world("ravi"), world("tara"), world("meera")
    ravi.open(f"/knowledge/{world.state['dye']}")
    ravi.el("button-plan-transfer-from-item").click()
    ravi.fill(input_transfer_title="Dyeing to Tara")
    assert ravi.el("input-transfer-area").input_value() == "Dyeing"
    ravi.el("input-transfer-successor").select_option(label="Tara Das · Successor")
    ravi.el("button-submit-transfer").click()
    ravi.page.get_by_text("Transfer plan created").wait_for()
    ravi.fill(input_new_task="Mix one vat alone")
    ravi.el("button-add-task").click()
    ravi.page.get_by_text("Mix one vat alone").wait_for()
    ravi.el("button-edit-transfer").click()
    ravi.fill(input_edit_title="Dyeing handover to Tara")
    ravi.el("button-save-transfer").click()
    ravi.page.locator("aside h2", has_text="Dyeing handover to Tara").wait_for()
    tara.open("/")
    tara.el("card-todo").get_by_text("Dyeing handover to Tara").click()
    plan = tara.api("GET", "/api/transfers")["body"][0]
    for task in plan["tasks"]:
        button = tara.el(f"button-toggle-task-{task['id']}")
        button.click()
        button.get_by_text("In Progress").wait_for()
        button.click()
        tara.fill(input_task_evidence="Done in hall 3")
        tara.el("button-complete-task").click()
        button.get_by_text("Completed").wait_for()
    tara.page.get_by_text("another Reviewer, Manager or Admin must verify you").wait_for()
    assert tara.api("POST", f"/api/transfers/{plan['id']}/verify", {"note": "I am ready"})["status"] == 403
    meera.open("/transfers")
    meera.fill(textarea_readiness="Mixed two vats without help")
    meera.shot("08-transfer")
    meera.el("button-verify-transfer").click()
    meera.page.get_by_text("Successor verified by Meera Iyer").wait_for()
    after = {r["area"]: r for r in meera.api("GET", "/api/risks")["body"]}["Dyeing"]
    assert after["score"] < world.state["risk"] and "Tara Das" in after["experts"]


def test_11_assistant(world):
    tara, meera = world("tara"), world("meera")
    tara.open("/assistant")
    tara.fill(textarea_assistant_question="How do I heat the vat for indigo dye mixing?")
    tara.el("button-send-assistant-question").click()
    answer = tara.el("text-assistant-answer")
    answer.get_by_text("55 degrees").wait_for()
    assert "without an AI service" in tara.el("card-answer").first.inner_text()  # no key is set, and the page says so
    tara.fill(textarea_assistant_question="Where are the spare warp beams kept, which rack?")
    tara.el("button-send-assistant-question").click()
    tara.page.get_by_text("rack twelve").first.wait_for()
    tara.fill(textarea_assistant_question="What is our parental leave policy?")
    tara.el("button-send-assistant-question").click()
    tara.page.get_by_text("I will not guess").wait_for()
    tara.shot("09-assistant")
    tara.el("button-not-helpful").first.click()
    tara.fill(input_feedback_note="We need this written down")
    tara.page.get_by_role("button", name="Send", exact=True).click()
    tara.page.get_by_test_id("input-feedback-note").wait_for(state="detached")
    tara.page.reload()
    tara.page.get_by_text("I will not guess").wait_for()  # saved
    assert tara.el("card-answer").count() == 3
    meera.open("/review")
    meera.el("section-unhelpful").get_by_text("We need this written down").wait_for()


def test_12_nobody_sees_what_they_may_not(world):
    salim, tara, hema, meera = world("salim"), world("tara"), world("hema"), world("meera")
    salim.open("/knowledge/new")
    salim.fill(input_knowledge_title="Secret mordant recipe", input_knowledge_area="Mordant lab", input_knowledge_description="The confidential mordant recipe with its suppliers and proportions.")
    salim.el("select-confidentiality").select_option("Restricted")
    salim.el("button-save-submit-knowledge").click()
    salim.page.wait_for_url(re.compile(r"/knowledge/k-"))
    secret = salim.page.url.rsplit("/", 1)[1]
    salim.open("/documents")
    salim.el("button-add-document").click()
    salim.el("select-upload-link").select_option(label="Secret mordant recipe")
    salim.el("input-upload-document").set_input_files({"name": "mordant-suppliers.txt", "mimeType": "text/plain", "buffer": b"Mordant comes from two suppliers."})
    salim.page.get_by_text("is linked as evidence").wait_for()
    assert meera.api("PATCH", f"/api/knowledge/{secret}", {"decision": "approve"})["status"] == 200

    # another organization, started the same way
    stranger = world("stranger", "Olga Berg", "203.0.113.77")
    stranger.open("/signup")
    stranger.fill(input_auth_name="Olga Berg", input_auth_org="Berg Textiles", input_auth_email=stranger.email, input_auth_password=PASSWORD)
    stranger.el("button-auth-submit").click()
    stranger.page.goto(link(stranger.email, "verify"))
    stranger.fill(input_auth_password=PASSWORD)
    stranger.el("button-auth-submit").click()
    stranger.page.wait_for_url(f"{BASE}/")

    lists = ["/api/knowledge", "/api/documents", "/api/areas", "/api/risks", "/api/activity", "/api/tasks", "/api/transfers", "/api/interviews", "/api/dashboard/summary", "/api/users", "/api/org"]
    for person in (tara, hema, stranger):
        for path in lists:
            assert "mordant" not in str(person.api("GET", path)["body"]).lower(), (person.name, path)
        assert person.api("GET", f"/api/knowledge/{secret}")["status"] == 404
        answer = person.api("POST", "/api/assistant/ask", {"question": "Which suppliers does the mordant recipe use?"})["body"]
        assert "two suppliers" not in str(answer) and answer["citations"] == [] and answer["sources"] == []
        person.open(f"/knowledge/{secret}")
        person.page.get_by_text("Knowledge item not found").wait_for()
    ids = {**world.state}
    for path in (f"/api/knowledge/{ids['dye']}", f"/api/handover/{ids['interview']}", f"/api/interviews/{ids['interview']}"):
        assert stranger.api("GET", path)["status"] == 404, path
    assert "Looms" not in str([stranger.api("GET", p)["body"] for p in lists])
    # the pages of somebody without the role offer less, and the server refuses it anyway
    tara.open("/admin")
    tara.page.get_by_text("Tara Das").first.wait_for()
    assert tara.el("button-invite-user").is_disabled() and tara.el("select-role-0").count() == 0
    assert tara.api("POST", "/api/invitations", {"email": "x@looms.example"})["status"] == 403
    assert tara.api("PATCH", "/api/org", {"name": "Taras Looms"})["status"] == 403


def test_13_administration(world):
    ravi, salim = world("ravi"), world("salim")
    ravi.open("/admin")
    ravi.el("button-admin-tab-settings").click()
    ravi.fill(input_org_name="Menon Looms Ltd")
    ravi.el("button-save-org-name").click()
    ravi.el("select-review-interval").select_option("30")
    ravi.el("toggle-aiAnswers").click()
    ravi.page.wait_for_function("document.querySelector('[data-testid=toggle-aiAnswers]').getAttribute('aria-checked') === 'true'")
    ravi.shot("10-settings")
    ravi.el("button-admin-tab-audit-log").click()
    for text in ("Successor verified", "Knowledge approved", "Person invited", "Settings updated"):
        ravi.page.get_by_text(text, exact=True).first.wait_for()
    ravi.el("button-admin-tab-people").click()
    row = ravi.page.locator("[data-testid^=row-admin-person]", has_text="Salim Khan")
    row.get_by_role("button", name="Edit").click()
    ravi.fill(input_edit_team="Dye house")
    ravi.el("button-save-person").click()
    ravi.page.get_by_text("Salim Khan was saved.").wait_for()
    row.get_by_role("button", name="Edit").click()
    ravi.el("button-toggle-active").click()
    row.get_by_text("Deactivated").wait_for()
    salim.open("/knowledge")
    salim.page.wait_for_url("**/login*")  # signed out at once
    assert salim.api("POST", "/api/auth/login", {"email": salim.email, "password": PASSWORD})["status"] == 403
    kept = ravi.api("GET", f"/api/knowledge/{world.state['dye']}")["body"]
    assert kept["owner"] == "Salim Khan" and kept["status"] == "Verified"


def test_14_small_screens_and_no_errors_anywhere(world):
    tara = world("tara")
    tara.page.set_viewport_size({"width": 390, "height": 800})
    for path in ("/", "/knowledge", "/knowledge/new", "/transfers", "/assistant", "/documents", "/account"):
        tara.open(path)
        tara.page.wait_for_load_state("networkidle")
        assert tara.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"{path} is wider than a phone"
    assert world.problems == []
