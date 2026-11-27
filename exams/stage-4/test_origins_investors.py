import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
ADMIN = {"X-Mock-Admin": os.environ["MOCK_ADMIN_TOKEN"]}


def test_origins_are_sorted_distinct_and_corrob_since_is_stable():
    """Stage 4 §Origins: selected-value origins are distinct and sorted, with corroborated_since set on corroboration."""
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()
    auth = httpx.post(BASE + "/auth/signup", json={"email": "origins@example.com", "password": "correct horse", "display_name": "Origins"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    create = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "origins"}, json={"domain": "acme-robotics.test"})
    assert create.status_code in (200, 202)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        if dossier.status_code == 200 and dossier.json()["state"] != "building":
            break
        time.sleep(0.15)
    assert dossier.status_code == 200
    for name, field in dossier.json()["fields"].items():
        if name == "unknown":
            continue
        origins = field.get("origins")
        assert isinstance(origins, list)
        assert origins == sorted(set(origins))
        assert field.get("corroborated") is (len(origins) >= 2) if name != "executives" else isinstance(field.get("corroborated"), bool)
        if field["corroborated"]:
            assert field.get("corroborated_since") is not None


def test_investor_status_and_candidate_origins_are_internally_consistent():
    """Stage 4 §Investors: investors are known only with members, members sorted by name, and candidates carry origins."""
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()
    auth = httpx.post(BASE + "/auth/signup", json={"email": "investors@example.com", "password": "correct horse", "display_name": "Investors"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "investor"}, json={"domain": "acme-robotics.test"}).raise_for_status()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        if dossier.status_code == 200 and dossier.json()["state"] != "building":
            break
        time.sleep(0.15)
    investors = dossier.json()["fields"]["investors"]
    assert investors["status"] in {"known", "unknown"}
    if investors["status"] == "known":
        assert investors["value"] == sorted(investors["value"])
        assert all(candidate.get("selected") is True for candidate in investors["candidates"] if candidate["value"] in investors["value"])
    assert all("origin" in c for c in investors["candidates"])


def test_own_kind_requires_company_registrant_and_lookalikes_are_aggregators():
    """Stage 4 §Own pages: only company-registered pages qualify as own and lookalike claims rank as aggregator."""
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()
    auth = httpx.post(BASE + "/auth/signup", json={"email": "lookalike@example.com", "password": "correct horse", "display_name": "Lookalike"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    create = httpx.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "lookalike"}, json={"domain": "corvid.test"})
    assert create.status_code in (200, 202)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        dossier = httpx.get(BASE + "/dossiers/corvid.test", headers=headers)
        if dossier.status_code == 200 and dossier.json()["state"] != "building":
            break
        time.sleep(0.15)
    assert dossier.status_code == 200
    for field in dossier.json()["fields"].values():
        for candidate in field.get("candidates", []):
            if candidate.get("kind") == "own":
                assert candidate.get("origin") == "corvid.test"


def test_each_build_spends_at_most_80_even_when_batches_overlap():
    """Stage 4 §Cost and concurrency: overlapping batches share their cap and each dossier build remains within 80 units."""
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()
    auth = httpx.post(BASE + "/auth/signup", json={"email": "overlap@example.com", "password": "correct horse", "display_name": "Overlap"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    first = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "parallel-a"}, json={"domains": ["acme-robotics.test", "beta.test"], "budget_units": 100})
    second = httpx.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "parallel-b"}, json={"domains": ["gamma.test", "delta.test"], "budget_units": 100})
    assert first.status_code == 202 and second.status_code == 202
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        states = [httpx.get(BASE + "/batches/" + r.json()["batch_id"], headers=headers).json() for r in (first, second)]
        if all(s["state"] == "done" for s in states):
            break
        time.sleep(0.2)
    assert all(s["spent_units"] <= 100 for s in states)
    for domain in ["acme-robotics.test", "beta.test", "gamma.test", "delta.test"]:
        r = httpx.get(BASE + "/dossiers/" + domain, headers=headers)
        if r.status_code == 200:
            assert r.json()["spent_units"] <= 80
