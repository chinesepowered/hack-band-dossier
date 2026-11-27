import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
ADMIN = {"X-Mock-Admin": os.environ["MOCK_ADMIN_TOKEN"]}


def reset():
    httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10).raise_for_status()
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()


def auth(client, email="batches@example.com"):
    r = client.post(BASE + "/auth/signup", json={"email": email, "password": "correct horse", "display_name": "Batch"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_batch_validates_budget_as_422_for_wrong_json_types():
    """Stage 4 §Batches: budget_units missing or non-integer/wrong-type values return 422 validation_failed."""
    reset()
    with httpx.Client() as client:
        headers = auth(client)
        for index, value in enumerate([None, "20", True, 1.5, 0, 100001]):
            body = {"domains": [f"c{index}.test"]}
            if value is not None:
                body["budget_units"] = value
            response = client.post(BASE + "/batches", headers={**headers, "Idempotency-Key": f"budget-{index}"}, json=body)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_failed"


def test_batch_domains_limits_normalization_and_duplicate_validation():
    """Stage 4 §Batches: domains are normalized, limited to 1..50, and duplicate normalized entries are rejected."""
    reset()
    with httpx.Client() as client:
        headers = auth(client)
        bodies = [
            {"domains": [], "budget_units": 10},
            {"domains": ["a.test"] * 51, "budget_units": 1000},
            {"domains": ["Acme.test", "www.acme.test."], "budget_units": 100},
            {"domains": ["ok.test", "https://bad.test/path"], "budget_units": 100},
        ]
        for index, body in enumerate(bodies):
            response = client.post(BASE + "/batches", headers={**headers, "Idempotency-Key": f"invalid-{index}"}, json=body)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_failed"


def test_batch_owner_visibility_and_replay_response():
    """Stage 4 §Batches and §7: batches are owner-scoped, hidden from other users and replay their original response."""
    reset()
    with httpx.Client(timeout=10) as client:
        owner = auth(client)
        other = auth(client, "other-batch@example.com")
        response = client.post(BASE + "/batches", headers={**owner, "Idempotency-Key": "batch-key"}, json={"domains": ["acme-robotics.test"], "budget_units": 100})
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["state"] == "running"
        assert body["budget_units"] == 100
        replay = client.post(BASE + "/batches", headers={**owner, "Idempotency-Key": "batch-key"}, json={"domains": ["acme-robotics.test"], "budget_units": 100})
        assert replay.status_code == 200
        assert replay.json() == body
        batch_id = body["batch_id"]
        hidden = client.get(BASE + "/batches/" + batch_id, headers=other)
        assert hidden.status_code == 404
        owned = client.get(BASE + "/batches/" + batch_id, headers=owner)
        assert owned.status_code == 200
        assert owned.json()["batch_id"] == batch_id


def test_batch_detail_tracks_completion_and_shared_spend_never_exceeds_budget():
    """Stage 4 §Batches: batch transitions running to done and aggregate spending stays within its shared budget."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = auth(client)
        created = client.post(BASE + "/batches", headers={**headers, "Idempotency-Key": "small"}, json={"domains": ["acme-robotics.test", "beta.test"], "budget_units": 45})
        assert created.status_code == 202
        batch = created.json()
        assert [entry["domain"] for entry in batch["dossiers"]] == ["acme-robotics.test", "beta.test"]
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            current = client.get(BASE + "/batches/" + batch["batch_id"], headers=headers)
            assert current.status_code == 200
            state = current.json()
            assert state["spent_units"] <= state["budget_units"]
            if state["state"] == "done":
                break
            time.sleep(0.2)
        assert state["state"] == "done"
        assert state["spent_units"] <= 45
        assert all(item["state"] in {"ready", "failed", "building"} for item in state["dossiers"])


def test_missing_batch_and_missing_idempotency_errors():
    """Stage 4 §Batches: unknown batch IDs are not_found and missing Idempotency-Key is reported precisely."""
    reset()
    with httpx.Client() as client:
        headers = auth(client)
        missing = client.get(BASE + "/batches/does-not-exist", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"
        no_key = client.post(BASE + "/batches", headers=headers, json={"domains": ["a.test"], "budget_units": 10})
        assert no_key.status_code == 400
        assert no_key.json()["error"]["code"] == "missing_idempotency_key"
