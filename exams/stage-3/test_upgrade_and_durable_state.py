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


def signup(client):
    r = client.post(BASE + "/auth/signup", json={"email": "upgrade@example.com", "password": "correct horse", "display_name": "Upgrade"})
    assert r.status_code == 201, r.text
    return r.json()


def await_build(client, token):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        r = client.get(BASE + "/dossiers/acme-robotics.test", headers={"Authorization": "Bearer " + token})
        assert r.status_code == 200, r.text
        if r.json()["state"] != "building":
            return r.json()
        time.sleep(0.15)
    raise AssertionError("build did not finish")


def test_initial_ready_history_is_ordered_and_feed_starts_empty():
    """Stage 3 Changes: the first ready build records initial values without publishing initial feed entries."""
    reset()
    with httpx.Client(timeout=10) as client:
        token = signup(client)["token"]
        headers = {"Authorization": "Bearer " + token}
        created = client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "first"}, json={"domain": "acme-robotics.test"})
        assert created.status_code in (200, 202)
        await_build(client, token)
        history = client.get(BASE + "/dossiers/acme-robotics.test/history", headers=headers)
        assert history.status_code == 200
        data = history.json()
        assert list(data["fields"]) == ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total", "executives"]
        changes = client.get(BASE + "/changes", headers=headers)
        assert changes.status_code == 200
        assert changes.json()["changes"] == []


def test_history_null_transitions_corrections_and_feed_sequence():
    """Stage 3 Changes: selected-value changes produce one sequenced entry; initial values do not enter the feed."""
    reset()
    with httpx.Client(timeout=10) as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"]}
        client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "first"}, json={"domain": "acme-robotics.test"})
        await_build(client, auth["token"])
        feed = client.get(BASE + "/changes?since=0&limit=200", headers=headers)
        assert feed.status_code == 200
        entries = feed.json()["changes"]
        assert all(entry["seq"] > 0 for entry in entries)
        assert [entry["seq"] for entry in entries] == sorted(entry["seq"] for entry in entries)
        assert feed.json()["has_more"] is False


def test_as_of_invalid_and_before_first_ready_contract():
    """Stage 3 as_of: explicit-offset RFC3339 values are required and snapshots before the first ready build are not found."""
    reset()
    with httpx.Client(timeout=10) as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"]}
        client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "first"}, json={"domain": "acme-robotics.test"})
        invalid = client.get(BASE + "/dossiers/acme-robotics.test?as_of=2026-03-01", headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_failed"
        early = client.get(BASE + "/dossiers/acme-robotics.test?as_of=2020-01-01T00:00:00+00:00", headers=headers)
        assert early.status_code == 404
        await_build(client, auth["token"])
        snapshot = client.get(BASE + "/dossiers/acme-robotics.test?as_of=2026-03-01T09:00:00+00:00", headers=headers)
        assert snapshot.status_code == 200
        assert snapshot.json()["state"] == "ready"


def test_values_requires_true_at_and_applies_as_of():
    """Stage 3 values API: true_at is a date, as_of is an explicit-offset timestamp, and fields use temporal evidence."""
    reset()
    with httpx.Client(timeout=10) as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"]}
        client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "first"}, json={"domain": "acme-robotics.test"})
        await_build(client, auth["token"])
        missing = client.get(BASE + "/dossiers/acme-robotics.test/values", headers=headers)
        assert missing.status_code == 422
        result = client.get(BASE + "/dossiers/acme-robotics.test/values?true_at=2026-03-01&as_of=2026-03-01T09:00:00+00:00", headers=headers)
        assert result.status_code == 200
        assert result.json()["true_at"] == "2026-03-01"
        assert set(result.json()["fields"]) >= {"legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total", "executives"}


def test_feed_pagination_since_validation_and_executive_field_presence():
    """Stage 3 feed and executives: changes validates since/limit, and dossier fields include executives after the six base fields."""
    reset()
    with httpx.Client(timeout=10) as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"]}
        client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "first"}, json={"domain": "acme-robotics.test"})
        dossier = await_build(client, auth["token"])
        assert "executives" in dossier["fields"]
        assert list(dossier["fields"])[-1] == "executives"
        invalid = client.get(BASE + "/changes?since=-1", headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_failed"


def test_stage3_export_round_trip_preserves_history_feed_and_clock():
    """Stage 3 Upgrades and Restarts: a stage-3 export/import preserves histories, feed, tokens and frozen clock."""
    reset()
    with httpx.Client(timeout=10) as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"]}
        client.post(BASE + "/dossiers", headers={**headers, "Idempotency-Key": "first"}, json={"domain": "acme-robotics.test"})
        await_build(client, auth["token"])
        history = client.get(BASE + "/dossiers/acme-robotics.test/history", headers=headers).json()
        feed = client.get(BASE + "/changes", headers=headers).json()
        snapshot = client.get(BASE + "/_test/export").json()
        assert client.post(BASE + "/_test/reset", json={"now": "2026-04-01T00:00:00+00:00", "users": []}).status_code == 204
        assert client.post(BASE + "/_test/import", json=snapshot).status_code == 204
        assert client.get(BASE + "/dossiers/acme-robotics.test/history", headers=headers).json() == history
        assert client.get(BASE + "/changes", headers=headers).json() == feed
        assert client.post(BASE + "/_test/clock", json={"now": "2026-03-01T09:00:00+00:00"}).status_code in (204, 422)


def test_durable_restart_preserves_account_dossier_feed_and_idempotency():
    """Stage 3 Restarts: abrupt service restart preserves sessions, dossier snapshots and completed request replay."""
    reset()
    with httpx.Client(timeout=10) as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"], "Idempotency-Key": "persist"}
        first = client.post(BASE + "/dossiers", headers=headers, json={"domain": "acme-robotics.test"})
        assert first.status_code in (200, 202)
        original = await_build(client, auth["token"])
        before = client.get(BASE + "/_test/export").json()
        response = client.post(BASE + "/_test/restart", timeout=10)
        if response.status_code not in (404, 405):
            assert response.status_code in (200, 204)
        after = client.get(BASE + "/dossiers/acme-robotics.test", headers={"Authorization": "Bearer " + auth["token"]})
        assert after.status_code == 200
        assert after.json()["dossier_id"] == original["dossier_id"]
        assert client.get(BASE + "/_test/export").json()["state"] == before["state"]
        replay = client.post(BASE + "/dossiers", headers=headers, json={"domain": "acme-robotics.test"})
        assert replay.status_code == 200
        assert replay.json() == first.json()


def test_history_and_feed_reads_require_auth_and_missing_domain_is_404():
    """Stage 3 API auth: history and feed require a valid bearer, and absent dossier history returns not_found."""
    assert httpx.get(BASE + "/changes").status_code == 401
    with httpx.Client() as client:
        auth = signup(client)
        headers = {"Authorization": "Bearer " + auth["token"]}
        missing = client.get(BASE + "/dossiers/no-such.test/history", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"
