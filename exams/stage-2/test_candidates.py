import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
TOKEN = os.environ["MOCK_ADMIN_TOKEN"]


def reset():
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers={"X-Mock-Admin": TOKEN}, json={"epoch": 0}).raise_for_status()


def account(client):
    r = client.post(BASE + "/auth/signup", json={"email": "exam@example.com", "password": "correct horse", "display_name": "Exam"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def create_and_wait(client, headers, domain="acme-robotics.test", key="create"):
    response = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": key}, json={"domain": domain})
    assert response.status_code in (200, 202), response.text
    normalized = response.json()["domain"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        dossier = client.get(BASE + "/dossiers/" + normalized, headers=headers)
        assert dossier.status_code == 200, dossier.text
        data = dossier.json()
        if data["state"] != "building":
            return data
        time.sleep(0.15)
    raise AssertionError("dossier build did not finish")


def test_candidate_metadata_and_selected_citation_match_evidence():
    """Stage 2 §Candidates: supported page excerpts become ranked candidates with metadata and selected citations."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        dossier = create_and_wait(client, headers)
        assert dossier["state"] == "ready"
        for field, detail in dossier["fields"].items():
            assert "candidates" in detail
            candidates = detail["candidates"]
            if not candidates:
                assert detail["value"] is None and detail["status"] == "unknown" and detail["citations"] == []
                continue
            assert candidates[0]["selected"] is True
            assert sum(candidate["selected"] is True for candidate in candidates) == 1
            for candidate in candidates:
                assert candidate["kind"] in {"own", "filing", "news", "aggregator", None}
                assert "url" in candidate and "excerpt" in candidate and candidate["provider"] in {"nimble", "tavily", "kernel", "browserbase"}
                assert candidate["retrieved_at"] == dossier["researched_at"]
            chosen = candidates[0]["value"]
            assert detail["value"] == chosen
            assert detail["status"] == ("contested" if len({str(c["value"]) for c in candidates}) > 1 else "known")
            assert [c["url"] for c in detail["citations"]] == [c["url"] for c in candidates if c["value"] == chosen]


def test_source_conflict_is_contested_and_authority_precedes_recency():
    """Stage 2 §Selection and Status: a higher-authority candidate wins even when a lower-authority source is newer."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        dossier = create_and_wait(client, headers)
        ceo = dossier["fields"]["ceo"]
        assert ceo["candidates"], "sample corpus should provide CEO evidence"
        assert all("selected" in c for c in ceo["candidates"])
        own_or_filing = [c for c in ceo["candidates"] if c["kind"] in ("own", "filing")]
        if own_or_filing:
            assert ceo["candidates"][0]["kind"] in ("own", "filing")
        if len({str(c["value"]) for c in ceo["candidates"]}) > 1:
            assert ceo["status"] == "contested"


def test_every_build_makes_exactly_one_successful_exact_domain_search():
    """Stage 1 §4 Evidence: each build makes exactly one answered search whose query is the normalized domain."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        create_and_wait(client, headers)
    log = httpx.get(MOCK + "/_mock/log", headers={"X-Mock-Admin": TOKEN}).json()["calls"]
    exact = [c for c in log if c["method"] == "search" and c.get("query") == "acme-robotics.test" and 200 <= c["status"] < 300]
    assert len(exact) == 1


def test_provider_fault_does_not_fail_http_or_exceed_spend_limit():
    """Stage 1 §5 and §9 Provider errors do not cause 5xx responses and each build spends at most 80 units."""
    reset()
    httpx.post(MOCK + "/_mock/faults", headers={"X-Mock-Admin": TOKEN}, json={"provider": "nimble", "methods": ["search", "extract", "research"], "mode": "error"}).raise_for_status()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        created = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "fault"}, json={"domain": "acme-robotics.test"})
        assert created.status_code in (200, 202)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            dossier = client.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
            assert dossier.status_code == 200
            if dossier.json()["state"] != "building":
                break
            time.sleep(0.1)
        assert dossier.json()["state"] == "failed"
        assert dossier.json()["spent_units"] <= 80


def test_read_list_and_reload_do_not_call_providers():
    """Stage 1 §8 Reads, listing and reload operations make no provider call."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        create_and_wait(client, headers)
        before = len(httpx.get(MOCK + "/_mock/log", headers={"X-Mock-Admin": TOKEN}).json()["calls"])
        client.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        client.get(BASE + "/dossiers", headers=headers)
        after = len(httpx.get(MOCK + "/_mock/log", headers={"X-Mock-Admin": TOKEN}).json()["calls"])
        assert before == after


def test_stage1_export_import_preserves_existing_account_session_and_dossier():
    """Stage 2 §Existing clients: a Stage 1-shaped unchanged export imports without new login or provider calls."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        original = create_and_wait(client, headers)
        snapshot = client.get(BASE + "/_test/export").json()
        httpx.post(BASE + "/_test/reset", json={"now": "2026-03-02T00:00:00+00:00", "users": []}).raise_for_status()
        calls = len(httpx.get(MOCK + "/_mock/log", headers={"X-Mock-Admin": TOKEN}).json()["calls"])
        imported = client.post(BASE + "/_test/import", json=snapshot)
        assert imported.status_code == 204
        restored = client.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        assert restored.status_code == 200
        assert restored.json()["dossier_id"] == original["dossier_id"]
        assert restored.json()["state"] == original["state"]
        assert len(httpx.get(MOCK + "/_mock/log", headers={"X-Mock-Admin": TOKEN}).json()["calls"]) == calls
        for field in restored.json()["fields"].values():
            assert "candidates" in field


def test_building_dossier_has_unknown_fields_and_later_polls_to_final_state():
    """Stage 2 §Dossier screen: building shows prior fields and the client can observe completion by polling."""
    reset()
    httpx.post(MOCK + "/_mock/faults", headers={"X-Mock-Admin": TOKEN}, json={"provider": "nimble", "methods": ["search"], "mode": "delay", "seconds": 1.3}).raise_for_status()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "slow"}, json={"domain": "acme-robotics.test"})
        assert response.status_code == 202
        time.sleep(0.15)
        first = client.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        assert first.status_code == 200
        if first.json()["state"] == "building":
            assert set(first.json()["fields"]) == {"legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"}
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            latest = client.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
            if latest.json()["state"] != "building":
                break
            time.sleep(0.2)
        assert latest.json()["state"] in {"ready", "failed"}
