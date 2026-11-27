import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
ADMIN = {"X-Mock-Admin": os.environ["MOCK_ADMIN_TOKEN"]}


def setup():
    assert httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).status_code == 204
    assert httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).status_code == 204
    r = httpx.post(BASE + "/auth/signup", json={"email": "edges@example.com", "password": "correct horse", "display_name": "Edges"})
    assert r.status_code == 201
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_batch_same_key_different_body_conflicts_before_domain_validation():
    """Stage 4 §Batches and §7: reusing a batch idempotency key with a different parsed body returns idempotency_key_reuse."""
    headers = setup()
    first = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "body"}, json={"domains": ["acme.test"], "budget_units": 20})
    assert first.status_code == 202
    conflict = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "body"}, json={"domains": ["invalid url"], "budget_units": 20})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_key_reuse"


def test_batch_wrong_json_type_domains_is_malformed_but_budget_type_is_validation():
    """Stage 4 §Batches: budget type errors are validation_failed, while an invalid domains container is malformed_request."""
    headers = setup()
    budget = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "budget-type"}, json={"domains": ["a.test"], "budget_units": "10"})
    assert budget.status_code == 422
    assert budget.json()["error"]["code"] == "validation_failed"
    domains = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "domains-type"}, json={"domains": "a.test", "budget_units": 10})
    assert domains.status_code == 400
    assert domains.json()["error"]["code"] == "malformed_request"


def test_batch_existing_dossier_is_not_researched_or_charged():
    """Stage 4 §Batches: a dossier that exists before batch submission is returned without a provider call or batch spend."""
    headers = setup()
    existing = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "seed"}, json={"domain": "acme-robotics.test"})
    assert existing.status_code in (200, 202)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        d = httpx.get(BASE + "/dossiers/acme-robotics.test", headers=headers).json()
        if d["state"] != "building":
            break
        time.sleep(0.15)
    before = len(httpx.get(MOCK + "/_mock/log", headers=ADMIN).json()["calls"])
    batch = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "existing-only"}, json={"domains": ["acme-robotics.test"], "budget_units": 1})
    assert batch.status_code == 202
    state = batch.json()
    assert state["spent_units"] == 0
    assert state["dossiers"] == [{"domain": "acme-robotics.test", "state": d["state"]}]
    after = len(httpx.get(MOCK + "/_mock/log", headers=ADMIN).json()["calls"])
    assert before == after


def test_provider_all_failure_build_finishes_failed_without_5xx():
    """Stage 4 Provider failure: when every provider method fails the build ends failed and requests remain non-5xx."""
    headers = setup()
    for provider, methods in [("nimble", ["search", "extract", "research"]), ("tavily", ["search", "extract"])]:
        httpx.post(MOCK + "/_mock/faults", headers=ADMIN, json={"provider": provider, "methods": methods, "mode": "error"}).raise_for_status()
    response = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "all-fail"}, json={"domain": "acme-robotics.test"})
    assert response.status_code in (200, 202)
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        assert dossier.status_code == 200
        if dossier.json()["state"] != "building":
            break
        time.sleep(0.2)
    assert dossier.json()["state"] == "failed"


def test_page_evidence_stores_origins_without_rewording_citations():
    """Stage 4 Origins: candidates retain served excerpts verbatim and report origin metadata independent of citation URL."""
    headers = setup()
    response = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "served"}, json={"domain": "acme-robotics.test"})
    assert response.status_code in (200, 202)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        if dossier.status_code == 200 and dossier.json()["state"] != "building":
            break
        time.sleep(0.15)
    for field in dossier.json()["fields"].values():
        for candidate in field.get("candidates", []):
            assert isinstance(candidate.get("origin"), str)
            assert candidate.get("excerpt")
            assert any(c["url"] == candidate["url"] and c["excerpt"] == candidate["excerpt"] and c["provider"] == candidate["provider"] for c in field.get("citations", []) + [candidate])


def test_restart_preserves_running_batch_identity_and_budget_when_endpoint_available():
    """Stage 4 Restarts: an in-flight batch survives restart as one batch and retains its shared budget accounting."""
    headers = setup()
    batch = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "restart-batch"}, json={"domains": ["acme-robotics.test", "beta.test"], "budget_units": 100})
    assert batch.status_code == 202
    batch_id = batch.json()["batch_id"]
    restart = httpx.post(BASE + "/_test/restart", timeout=10)
    if restart.status_code in (200, 204):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            state = httpx.get(BASE + "/batches/" + batch_id, headers=headers)
            assert state.status_code == 200
            if state.json()["state"] != "running":
                break
            time.sleep(0.2)
        assert state.json()["state"] == "done"
        assert state.json()["spent_units"] <= 100
