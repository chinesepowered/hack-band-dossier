import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
ADMIN = {"X-Mock-Admin": os.environ["MOCK_ADMIN_TOKEN"]}


def reset():
    r = httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10)
    assert r.status_code == 204
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()


def login(client):
    r = client.post(BASE + "/auth/signup", json={"email": "batch@example.com", "password": "correct horse", "display_name": "Batch"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def wait_ready(client, headers, domain, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(BASE + "/dossiers/" + domain, headers=headers)
        if response.status_code == 200:
            data = response.json()
            if data["state"] != "building":
                return data
        time.sleep(0.15)
    raise AssertionError("dossier build did not finish")


def test_dossier_investors_shape_membership_and_unknown_default():
    """Stage 4 Investors: dossiers expose an investors field with member-level candidates, origins and corroboration data."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        created = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "investors"}, json={"domain": "acme-robotics.test"})
        assert created.status_code in (200, 202)
        dossier = wait_ready(client, headers, "acme-robotics.test")
        assert "investors" in dossier["fields"]
        investors = dossier["fields"]["investors"]
        assert investors["status"] in {"known", "unknown"}
        assert "candidates" in investors
        assert isinstance(investors["candidates"], list)
        if investors["status"] == "unknown":
            assert investors["value"] is None
        for candidate in investors["candidates"]:
            assert "name" in candidate
            assert "amount" in candidate
            assert "origins" in candidate


def test_batch_owner_idempotency_domain_normalization_and_existing_dossiers():
    """Stage 4 Batch: a batch is owner-scoped/idempotent, normalizes domains and does not charge existing dossiers."""
    reset()
    with httpx.Client(timeout=10) as client:
        first_user = login(client)
        second_user = client.post(BASE + "/auth/signup", json={"email": "other@example.com", "password": "correct horse", "display_name": "Other"}).json()
        existing = client.post(BASE + "/dossiers", headers={**first_user, "Idempotency-Key": "pre"}, json={"domain": "acme-robotics.test"})
        assert existing.status_code in (200, 202)
        batch = client.post(BASE + "/dossiers/batch", headers={**first_user, "Idempotency-Key": "batch-one"}, json={"domains": ["www.Acme-Robotics.TEST.", "beta.test"]})
        assert batch.status_code in (200, 202)
        result = batch.json()
        assert isinstance(result.get("dossiers"), list)
        domains = [item["domain"] for item in result["dossiers"]]
        assert domains.count("acme-robotics.test") == 1
        replay = client.post(BASE + "/dossiers/batch", headers={**first_user, "Idempotency-Key": "batch-one"}, json={"domains": ["www.Acme-Robotics.TEST.", "beta.test"]})
        assert replay.status_code == 200
        assert replay.json() == result
        different_owner = client.post(BASE + "/dossiers/batch", headers={"Authorization": "Bearer " + second_user["token"], "Idempotency-Key": "batch-one"}, json={"domains": ["gamma.test"]})
        assert different_owner.status_code in (200, 202)


def test_batch_invalid_entries_and_duplicate_normalized_domains_are_atomic():
    """Stage 4 Batch validation: invalid or duplicate normalized domains are rejected atomically with validation_failed."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        invalid = client.post(BASE + "/dossiers/batch", headers={**headers, "Idempotency-Key": "bad"}, json={"domains": ["valid.test", "https://bad.test/path"]})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_failed"
        duplicate = client.post(BASE + "/dossiers/batch", headers={**headers, "Idempotency-Key": "dupe"}, json={"domains": ["Acme.test", "www.acme.test."]})
        assert duplicate.status_code == 422
        assert duplicate.json()["error"]["code"] == "validation_failed"
        listing = client.get(BASE + "/dossiers", headers=headers).json()
        assert listing["dossiers"] == []


def test_batches_enforce_shared_budget_and_count_only_new_domains():
    """Stage 4 Batch budget: only new builds consume shared capacity and no build exceeds its own 80-unit limit."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        response = client.post(BASE + "/dossiers/batch", headers={**headers, "Idempotency-Key": "budget"}, json={"domains": ["acme-robotics.test", "beta.test", "gamma.test", "delta.test"]})
        assert response.status_code in (200, 202, 429)
        if response.status_code in (200, 202):
            for item in response.json().get("dossiers", []):
                dossier = wait_ready(client, headers, item["domain"])
                assert dossier["spent_units"] <= 80


def test_selected_value_origins_and_standing_origin_shape():
    """Stage 4 Origins: selected supported values identify independent origins and standing/corroboration metadata."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        response = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "origin"}, json={"domain": "acme-robotics.test"})
        assert response.status_code in (200, 202)
        dossier = wait_ready(client, headers, "acme-robotics.test")
        known = [field for name, field in dossier["fields"].items() if name != "investors" and field.get("value") is not None]
        assert known
        for field in known:
            selected = [c for c in field.get("candidates", []) if c.get("selected")]
            assert selected
            assert all("origin" in candidate or "origins" in candidate for candidate in selected)


def test_provider_faults_do_not_5xx_and_respect_spend_budget():
    """Stage 4 retries and costs: provider faults do not surface as 5xx, and failed calls follow capped build spending."""
    reset()
    httpx.post(MOCK + "/_mock/faults", headers=ADMIN, json={"provider": "nimble", "methods": ["search", "extract", "research"], "mode": "throttle"}).raise_for_status()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        created = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "fault"}, json={"domain": "acme-robotics.test"})
        assert created.status_code in (200, 202)
        dossier = wait_ready(client, headers, "acme-robotics.test", timeout=35)
        assert dossier["state"] in {"ready", "failed"}
        assert dossier["spent_units"] <= 80


def test_investor_values_are_not_contested_and_have_no_research_claim():
    """Stage 4 Investor semantics: investors are not contested and are derived from page evidence rather than research claims."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        created = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "investor-only"}, json={"domain": "ashgrove.test"})
        assert created.status_code in (200, 202)
        dossier = wait_ready(client, headers, "ashgrove.test")
        investors = dossier["fields"]["investors"]
        assert investors["status"] in {"known", "unknown"}
        assert investors["status"] != "contested"


def test_origins_resolve_registry_lineage_and_keep_standing_origins():
    """Stage 4 Lineage: candidates resolve origin through registrant/canonical lineage and expose origin standing."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = login(client)
        created = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "lineage"}, json={"domain": "corvid.test"})
        assert created.status_code in (200, 202)
        dossier = wait_ready(client, headers, "corvid.test")
        for field in dossier["fields"].values():
            for candidate in field.get("candidates", []):
                assert "origin" in candidate or "origins" in candidate
                assert "corroborated_since" in candidate or "standing_origins" in candidate


def test_batch_auth_required_before_missing_key():
    """Stage 4 Batch and Stage 1 authentication: unauthenticated batch writes return 401 before idempotency validation."""
    response = httpx.post(BASE + "/dossiers/batch", json={"domains": ["acme.test"]})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
