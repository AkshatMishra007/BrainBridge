"""Switching between tabs, in a real browser. Uses the demo people, so start the website as in docs/LOCAL_SETUP.md or as a
production build. Skipped without BASE_URL and on a server without demo data.

Counts requests and page loads instead of milliseconds, because those do not depend on how fast the computer is.
"""
from __future__ import annotations

import os
import re

import pytest

BASE = os.environ.get("BASE_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="set BASE_URL, see step 4 of tests/README.md")
pytest.importorskip("playwright", reason="pip install playwright && playwright install chromium")

TABS = {"knowledge": "/knowledge", "review-queue": "/review", "ai-interview": "/interview", "risk": "/risk", "transfers": "/transfers", "assistant": "/assistant",
        "documents": "/documents", "administration": "/admin", "dashboard": "/"}


class Site:
    def __init__(self, page):
        self.page, self.requests, self.loads = page, [], 0
        page.set_default_timeout(30_000)
        page.on("request", self._seen)

    def _seen(self, request):
        if request.is_navigation_request() and request.frame == self.page.main_frame:
            self.loads += 1
        elif "/api/" in request.url or ("_rsc=" in request.url and "next-router-prefetch" not in request.headers):
            self.requests.append(request.url.removeprefix(BASE))

    def sign_in(self, who, settle=True):
        self.page.goto(f"{BASE}/login")
        self.page.get_by_test_id("input-auth-email").fill(f"{who}@acme.test")
        self.page.get_by_test_id("input-auth-password").fill("BrainBridge@2026")
        self.page.get_by_test_id("button-auth-submit").click()
        self.page.wait_for_url(f"{BASE}/")
        if settle:
            self.settle()
        return self

    def settle(self):
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_function("document.querySelector('main h1') && !document.querySelector('main [aria-label=Loading]')")

    def tab(self, name):
        self.page.get_by_test_id(f"link-nav-{name}").click()
        self.page.wait_for_url(BASE + TABS[name])
        self.settle()

    def clear(self):
        self.requests.clear()
        self.loads = 0


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        if not page.request.get(f"{BASE}/api/auth/options").json().get("demo"):
            pytest.skip("this server has no demo data")
        yield browser
        browser.close()


@pytest.fixture()
def site(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    yield Site(context.new_page())
    context.close()


def test_switching_tabs_never_loads_the_whole_page_again(site):
    site.sign_in("priya").clear()
    for name in TABS:
        site.tab(name)
    assert site.loads == 0


def test_a_tab_visited_before_asks_for_nothing(site):
    site.sign_in("priya")
    for name in ("knowledge", "risk", "transfers", "knowledge"):
        site.tab(name)
    site.page.wait_for_timeout(300)
    site.clear()
    for name in ("transfers", "risk", "knowledge", "transfers", "knowledge"):  # right away, so everything is still fresh
        site.tab(name)
    assert site.requests == [] and site.loads == 0


@pytest.mark.parametrize("name", ["knowledge", "review-queue", "ai-interview", "transfers", "documents", "assistant"])
def test_resting_on_a_link_loads_what_the_tab_shows_first(site, name):
    site.sign_in("priya").clear()
    link = site.page.get_by_test_id(f"link-nav-{name}")
    link.hover()
    site.page.wait_for_timeout(400)
    site.page.wait_for_load_state("networkidle")
    early = [u for u in site.requests if u.startswith("/api/")]
    assert name == "transfers" or early  # the dashboard has loaded the transfers already
    link.click()
    site.page.wait_for_url(BASE + TABS[name])
    site.settle()
    asked = [u for u in site.requests if u.startswith("/api/")]
    assert len(asked) == len(set(asked)), "a prefetched answer was not used, so its key differs from the page's"


def test_passing_over_the_links_loads_nothing(site):
    site.sign_in("priya").clear()
    box = site.page.get_by_test_id("link-nav-ai-interview").bounding_box()
    site.page.mouse.move(box["x"] + 20, box["y"] + 5)
    site.page.mouse.move(700, 500)
    site.page.wait_for_timeout(300)
    assert [u for u in site.requests if u.startswith("/api/")] == []


def test_a_slow_tab_answers_the_click_at_once(site):
    held = []
    # A slow server: neither the page in advance nor the page after the click arrives until we let it.
    site.page.route(re.compile(r"/risk\?_rsc="), lambda route: held.append(route))
    site.sign_in("priya", settle=False)
    site.page.get_by_role("heading", level=1).wait_for()
    link = site.page.get_by_test_id("link-nav-risk")
    link.click()
    link.get_by_label("Opening").wait_for(timeout=2_000)
    assert site.page.url == f"{BASE}/"
    for route in held:
        route.continue_()
    site.page.wait_for_url(f"{BASE}/risk")
    link.get_by_label("Opening").wait_for(state="detached")


def test_a_change_shows_on_every_tab_at_once(site):
    site.sign_in("priya")
    site.tab("knowledge")
    site.tab("dashboard")
    name = "Written during a navigation test"
    site.page.get_by_test_id("link-nav-knowledge").click()
    site.page.get_by_test_id("link-write-knowledge").click()
    for key, value in {"title": name, "area": "Navigation", "description": "Only here to see whether lists show it at once."}.items():
        site.page.get_by_test_id(f"input-knowledge-{key}").fill(value)
    site.page.get_by_test_id("button-save-knowledge").click()
    site.page.wait_for_url(re.compile(r"/knowledge/k-"))
    item = site.page.url.rsplit("/", 1)[1]
    site.tab("knowledge")  # was cached without it a moment ago
    site.page.get_by_test_id(f"row-knowledge-{item}").wait_for()
    status = site.page.evaluate("id => fetch('/api/knowledge/' + id, {method: 'PATCH', headers: {'content-type': 'application/json'}, body: '{\"decision\":\"archive\"}'}).then(r => r.status)", item)
    assert status == 200


def test_the_next_person_sees_nothing_of_the_last_one(site):
    """Same window. Priya may open the Restricted item about payroll, Theo may not know that it exists."""
    site.sign_in("priya")
    for name in ("knowledge", "transfers", "dashboard", "knowledge"):
        site.tab(name)
    assert "payroll" in site.page.locator("main").text_content().lower()
    site.page.get_by_test_id("button-user-menu").click()
    site.page.get_by_test_id("button-sign-out").click()
    site.page.wait_for_url(re.compile("/login"))
    site.page.go_back()  # the cached pages are gone with the session
    site.page.wait_for_url(re.compile("/login"))
    site.sign_in("theo")
    for name in ("knowledge", "transfers", "dashboard"):
        site.tab(name)
        assert "payroll" not in site.page.locator("main").text_content().lower()


def test_a_failed_request_still_shows_its_message(site):
    site.sign_in("priya")
    site.page.route("**/api/knowledge?limit*", lambda route: route.fulfill(status=500, json={"error": "x"}))
    site.page.get_by_test_id("link-nav-knowledge").click()
    site.page.get_by_text("This could not be loaded.").wait_for()
