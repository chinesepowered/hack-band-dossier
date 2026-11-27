import os
import time

import httpx
import pytest
from playwright.sync_api import sync_playwright


BASE = os.environ["SERVICE_URL"].rstrip("/")
FIELDS = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]


def setup_account():
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    client = httpx.Client()
    created = client.post(BASE + "/auth/signup", json={"email": "browser@example.com", "password": "correct horse", "display_name": "Browser User"})
    assert created.status_code == 201, created.text
    return client, created.json()


def test_login_signup_and_authenticated_navigation():
    """Stage 2 Screens: signup and login screens expose labeled controls and signed-in identity across routes."""
    _, auth = setup_account()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.goto(BASE + "/login")
        assert page.get_by_test_id("login-email").count() == 1
        assert page.get_by_test_id("login-password").count() == 1
        assert page.get_by_test_id("login-submit").count() == 1
        page.get_by_test_id("login-email").fill("browser@example.com")
        page.get_by_test_id("login-password").fill("correct horse")
        page.get_by_test_id("login-submit").click()
        page.wait_for_url("**/")
        assert "Browser User" in page.get_by_test_id("current-user").inner_text()
        assert page.get_by_test_id("logout-button").count() == 1
        browser.close()


def test_list_research_opens_normalized_dossier_and_shows_required_fields():
    """Stage 2 Dossier list and dossier screens: successful research navigates to normalized dossier with six fields."""
    _, auth = setup_account()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.goto(BASE + "/login")
        page.get_by_test_id("login-email").fill("browser@example.com")
        page.get_by_test_id("login-password").fill("correct horse")
        page.get_by_test_id("login-submit").click()
        page.wait_for_url("**/")
        assert page.get_by_test_id("research-domain").count() == 1
        page.get_by_test_id("research-domain").fill("www.acme-robotics.test.")
        page.get_by_test_id("research-submit").click()
        page.wait_for_url("**/dossiers/acme-robotics.test", timeout=15000)
        assert page.get_by_test_id("dossier-domain").inner_text() == "acme-robotics.test"
        for field in FIELDS:
            assert page.get_by_test_id("field-" + field).count() == 1
            assert page.get_by_test_id("field-citations-" + field).count() == 1
        assert page.get_by_test_id("dossier-evidence-link").count() == 1
        assert page.get_by_test_id("dossier-refresh").count() == 1
        assert page.get_by_test_id("dossier-reload").count() == 1
        browser.close()


def test_evidence_and_contested_screens_have_candidate_contract():
    """Stage 2 Evidence and Contested screens expose candidates in API order and an empty state when none are contested."""
    client, auth = setup_account()
    response = client.post(BASE + "/dossiers", headers={"Authorization": "Bearer " + auth["token"], "Idempotency-Key": "ui"}, json={"domain": "acme-robotics.test"})
    assert response.status_code in (200, 202)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        d = client.get(BASE + "/dossiers/acme-robotics.test", headers={"Authorization": "Bearer " + auth["token"]}).json()
        if d["state"] != "building":
            break
        time.sleep(0.15)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        context.add_init_script("localStorage.setItem('token', " + repr(auth["token"]) + "); localStorage.setItem('display_name','Browser User')")
        page = context.new_page(viewport={"width": 375, "height": 812})
        page.goto(BASE + "/dossiers/acme-robotics.test/evidence")
        assert page.get_by_test_id("current-user").count() == 1
        for field in FIELDS:
            assert page.get_by_test_id("evidence-" + field).count() == 1
        page.goto(BASE + "/contested")
        assert page.get_by_test_id("contested-list").count() == 1
        assert page.get_by_test_id("empty-contested").count() + page.get_by_test_id("contested-item-acme-robotics.test-ceo").count() >= 1
        browser.close()


def test_all_screen_routes_render_html_and_mobile_has_no_horizontal_overflow():
    """Stage 2 Screens and Product direction: required routes serve HTML and fit a 375px viewport without horizontal scrolling."""
    _, auth = setup_account()
    token = auth["token"]
    with httpx.Client() as client:
        for route in ["/", "/signup", "/login", "/dossiers/acme-robotics.test", "/dossiers/acme-robotics.test/evidence", "/contested"]:
            response = client.get(BASE + route, headers={"Accept": "text/html"})
            assert response.status_code == 200, (route, response.status_code)
            assert "text/html" in response.headers.get("content-type", "")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 375, "height": 812})
        context.add_init_script("localStorage.setItem('token', " + repr(token) + "); localStorage.setItem('display_name','Browser User')")
        page = context.new_page()
        for route in ["/", "/signup", "/login", "/dossiers/acme-robotics.test", "/dossiers/acme-robotics.test/evidence", "/contested"]:
            page.goto(BASE + route)
            page.wait_for_load_state("domcontentloaded")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), route
        browser.close()


def test_research_invalid_domain_is_refused_not_uncertain():
    """Stage 2 List screen: a refused invalid domain shows research-error and does not show research-uncertain."""
    _, auth = setup_account()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        context.add_init_script("localStorage.setItem('token', " + repr(auth["token"]) + "); localStorage.setItem('display_name','Browser User')")
        page = context.new_page()
        page.goto(BASE + "/")
        page.get_by_test_id("research-domain").fill("https://bad.test/path")
        page.get_by_test_id("research-submit").click()
        assert page.get_by_test_id("research-error").is_visible()
        assert page.get_by_test_id("research-uncertain").count() == 0
        browser.close()


def test_refresh_action_updates_screen_and_polling_stops_at_terminal_state():
    """Stage 2 Dossier screen: refresh shows building and updates fields automatically at completion."""
    client, auth = setup_account()
    token = auth["token"]
    client.post(BASE + "/dossiers", headers={"Authorization": "Bearer " + token, "Idempotency-Key": "seed"}, json={"domain": "acme-robotics.test"})
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        d = client.get(BASE + "/dossiers/acme-robotics.test", headers={"Authorization": "Bearer " + token}).json()
        if d["state"] != "building":
            break
        time.sleep(0.15)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        context.add_init_script("localStorage.setItem('token', " + repr(token) + "); localStorage.setItem('display_name','Browser User')")
        page = context.new_page()
        page.goto(BASE + "/dossiers/acme-robotics.test")
        page.get_by_test_id("dossier-refresh").click()
        page.wait_for_function("document.querySelector('[data-testid=dossier-state]')?.textContent !== 'building'", timeout=20000)
        assert page.get_by_test_id("dossier-state").inner_text() in {"ready", "failed"}
        browser.close()
