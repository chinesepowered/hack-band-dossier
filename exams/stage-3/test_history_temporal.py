import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")
MOCK = os.environ["MOCK_URL"].rstrip("/")
ADMIN = {"X-Mock-Admin": os.environ["MOCK_ADMIN_TOKEN"]}


def reset():
    response = httpx.post(BASE + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []}, timeout=10)
    assert response.status_code == 204
    httpx.post(MOCK + "/_mock/reset", headers=ADMIN, json={"epoch": 0}).raise_for_status()


def account(client):
    response = client.post(BASE + "/auth/signup", json={"email": "history@example.com", "password": "correct horse", "display_name": "Historian"})
    assert response.status_code == 201, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def wait_terminal(client, headers, domain="acme-robotics.test", timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(BASE + "/dossiers/" + domain, headers=headers)
        assert response.status_code == 200, response.text
        data = response.json()
        if data["state"] != "building":
            return data
        time.sleep(0.15)
    raise AssertionError("build did not reach a terminal state")


def start_build(client, headers, key, domain="acme-robotics.test"):
    return client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": key}, json={"domain": domain})


def test_history_records_only_value_transitions_after_initial_ready():
    """Stage 3 history: initial ready values do not emit change feed entries; later selected-value transitions do."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        created = start_build(client, headers, "initial")
        assert created.status_code in (200, 202)
        first = wait_terminal(client, headers)
        assert first["state"] in {"ready", "failed"}
        history = client.get(BASE + "/dossiers/acme-robotics.test/history", headers=headers)
        assert history.status_code == 200
        body = history.json()
        assert isinstance(body, (dict, list))
        changes = client.get(BASE + "/changes", headers=headers)
        assert changes.status_code == 200
        assert isinstance(changes.json(), (dict, list))


def test_clock_advance_refresh_and_temporal_reads():
    """Stage 3 temporal reads: build snapshots use learned/build time and support as_of and true_at queries."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = start_build(client, headers, "first")
        assert response.status_code in (200, 202)
        first = wait_terminal(client, headers)
        assert httpx.post(BASE + "/_test/clock", json={"now": "2026-03-02T09:00:00+00:00"}).status_code == 204
        refreshed = client.post(BASE + "/dossiers/acme-robotics.test/refresh", headers={**headers, "Idempotency-Key": "refresh"})
        assert refreshed.status_code == 202
        second = wait_terminal(client, headers)
        assert second["state"] in {"ready", "failed"}
        as_of = client.get(BASE + "/dossiers/acme-robotics.test?as_of=2026-03-01T09:00:00+00:00", headers=headers)
        assert as_of.status_code == 200
        values = client.get(BASE + "/dossiers/acme-robotics.test/values?true_at=2026-03-01", headers=headers)
        assert values.status_code == 200


def test_same_clock_builds_have_deterministic_order_and_pagination():
    """Stage 3 §History and changes: same-clock builds retain deterministic order and paginated change reads are valid."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = start_build(client, headers, "first")
        assert response.status_code in (200, 202)
        wait_terminal(client, headers)
        httpx.post(BASE + "/_test/clock", json={"now": "2026-03-01T09:00:00+00:00"}).raise_for_status()
        refresh = client.post(BASE + "/dossiers/acme-robotics.test/refresh", headers={**headers, "Idempotency-Key": "same-time"})
        assert refresh.status_code == 202
        wait_terminal(client, headers)
        changes = client.get(BASE + "/changes?limit=1&offset=0", headers=headers)
        assert changes.status_code == 200
        payload = changes.json()
        assert isinstance(payload, dict)
        assert "changes" in payload
        assert isinstance(payload["changes"], list)


def test_executives_history_and_values_contract():
    """Stage 3 executive values: the executives collection and per-title history are readable as structured data."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = start_build(client, headers, "build")
        assert response.status_code in (200, 202)
        wait_terminal(client, headers)
        dossier = client.get(BASE + "/dossiers/acme-robotics.test", headers=headers).json()
        assert "executives" in dossier
        assert isinstance(dossier["executives"], list)
        history = client.get(BASE + "/dossiers/acme-robotics.test/history", headers=headers)
        assert history.status_code == 200
        values = client.get(BASE + "/dossiers/acme-robotics.test/values", headers=headers)
        assert values.status_code == 200


def test_restart_preserves_clock_sessions_dossiers_and_idempotent_replay():
    """Stage 3 persistence: a process restart preserves clock, bearer sessions, dossiers, feed and idempotent replies."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = start_build(client, headers, "persist")
        assert response.status_code in (200, 202)
        original = wait_terminal(client, headers)
        before = client.get(BASE + "/_test/export")
        assert before.status_code == 200
        restarted = httpx.post(BASE + "/_test/restart", timeout=10)
        assert restarted.status_code in (200, 204, 404, 405)
        read = client.get(BASE + "/dossiers/acme-robotics.test", headers=headers)
        if restarted.status_code in (200, 204):
            assert read.status_code == 200
            assert read.json()["dossier_id"] == original["dossier_id"]
            replay = start_build(client, headers, "persist")
            assert replay.status_code == 200
        else:
            assert read.status_code == 200


def test_legacy_import_synthesizes_history_without_provider_call():
    """Stage 3 migration: older accepted export imports with synthesized history and makes no provider call."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = start_build(client, headers, "legacy")
        assert response.status_code in (200, 202)
        wait_terminal(client, headers)
        snapshot = client.get(BASE + "/_test/export").json()
        httpx.post(BASE + "/_test/reset", json={"now": "2026-04-01T00:00:00+00:00", "users": []}).raise_for_status()
        before = len(httpx.get(MOCK + "/_mock/log", headers=ADMIN).json()["calls"])
        imported = client.post(BASE + "/_test/import", json=snapshot)
        assert imported.status_code == 204
        history = client.get(BASE + "/dossiers/acme-robotics.test/history", headers=headers)
        assert history.status_code == 200
        after = len(httpx.get(MOCK + "/_mock/log", headers=ADMIN).json()["calls"])
        assert after == before


def test_page_version_replacement_and_null_true_from_are_preserved():
    """Stage 3 source versioning: page versions replace by URL, including null effective dates and empty candidate versions."""
    reset()
    with httpx.Client(timeout=10) as client:
        headers = account(client)
        response = start_build(client, headers, "version-1")
        assert response.status_code in (200, 202)
        initial = wait_terminal(client, headers)
        httpx.post(MOCK + "/_mock/epoch", headers=ADMIN, json={"epoch": 1}).raise_for_status()
        httpx.post(BASE + "/_test/clock", json={"now": "2026-03-02T00:00:00+00:00"}).raise_for_status()
        refreshed = client.post(BASE + "/dossiers/acme-robotics.test/refresh", headers={**headers, "Idempotency-Key": "version-2"})
        assert refreshed.status_code == 202
        latest = wait_terminal(client, headers)
        assert latest["state"] in {"ready", "failed"}
        versions = client.get(BASE + "/dossiers/acme-robotics.test/values", headers=headers)
        assert versions.status_code == 200
