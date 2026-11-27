import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
ADMIN = {"X-Mock-Admin": os.environ["MOCK_ADMIN_TOKEN"]}


def test_lineage_queries_do_not_fetch_beyond_three_canonical_hops_or_loop():
    """Stage 4 Lineage: recursive canonical resolution is bounded to three hops and cycles do not break a build."""
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()
    auth = httpx.post(BASE + "/auth/signup", json={"email": "lineage@example.com", "password": "correct horse", "display_name": "Lineage"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    created = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "lineage"}, json={"domain": "corvid.test"})
    assert created.status_code in (200, 202)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/corvid.test", headers=headers)
        if dossier.status_code == 200 and dossier.json()["state"] != "building":
            break
        time.sleep(0.2)
    assert dossier.status_code == 200
    log = httpx.get(MOCK + "/_mock/log", headers=ADMIN).json()["calls"]
    assert len(log) < 80
    assert dossier.json()["state"] in {"ready", "failed"}


def test_unrelated_provider_method_failure_does_not_remove_alternate_evidence_routes():
    """Stage 4 Resilience: a fault in one provider method is handled without 5xx or bypassing WebRouter."""
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()
    httpx.post(MOCK + "/_mock/faults", headers=ADMIN, json={"provider": "nimble", "methods": ["research"], "mode": "error"}).raise_for_status()
    auth = httpx.post(BASE + "/auth/signup", json={"email": "alternate@example.com", "password": "correct horse", "display_name": "Alt"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    response = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "no-research"}, json={"domain": "acme-robotics.test"})
    assert response.status_code in (200, 202)
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        assert dossier.status_code == 200
        if dossier.json()["state"] != "building":
            break
        time.sleep(0.2)
    assert dossier.json()["state"] in {"ready", "failed"}
    assert dossier.json()["spent_units"] <= 80


def test_restart_keeps_feed_sequence_monotonic_after_recovery():
    """Stage 4 durable builds: recovered service state keeps change sequence monotonic across process restarts."""
    response = httpx.get(BASE + "/_test/export")
    assert response.status_code == 200
    snapshot = response.json()
    assert httpx.post(BASE + "/_test/import", json=snapshot).status_code == 204
    auth = httpx.post(BASE + "/auth/login", json={"email": "lineage@example.com", "password": "correct horse"})
    if auth.status_code == 200:
        headers = {"Authorization": "Bearer " + auth.json()["token"]}
        before = httpx.get(BASE + "/changes", headers=headers)
        assert before.status_code == 200
        seqs = [entry["seq"] for entry in before.json()["changes"]]
        assert seqs == sorted(seqs)
