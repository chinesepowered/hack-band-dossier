import httpx
from test_runtime_api import reset, service, signup


def test_export_import_preserves_login_tokens_dossiers_and_replays():
    """§10 Import atomically restores credentials, bearer tokens, dossiers and completed idempotent replies."""
    with httpx.Client(timeout=10) as client:
        reset(client)
        auth_result = signup(client)
        token = auth_result["token"]
        auth = {"Authorization": f"Bearer {token}"}
        first = client.post(service() + "/dossiers", headers={**auth, "Idempotency-Key": "keep"}, json={"domain": "acme.test"})
        exported = client.get(service() + "/_test/export")
        assert exported.status_code == 200
        snapshot = exported.json()
        assert snapshot["track"] == "dossier" and snapshot["format_version"] == 1
        reset(client)
        imported = client.post(service() + "/_test/import", json=snapshot)
        assert imported.status_code == 204
        logged = client.post(service() + "/auth/login", json={"email": "ada@example.com", "password": "correct horse"})
        assert logged.status_code == 200
        assert logged.json()["user_id"] == auth_result["user_id"]
        assert client.get(service() + "/dossiers/acme.test", headers=auth).status_code == 200
        replay = client.post(service() + "/dossiers", headers={**auth, "Idempotency-Key": "keep"}, json={"domain": "acme.test"})
        assert replay.status_code == 200
        assert replay.json() == first.json()


def test_invalid_import_does_not_change_destination():
    """§10 Invalid import returns validation_failed without replacing destination state."""
    with httpx.Client() as client:
        reset(client)
        user = signup(client)
        invalid = client.post(service() + "/_test/import", json={"track": "wrong", "format_version": 1, "state": {}})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_failed"
        assert client.get(service() + "/dossiers/a.test", headers={"Authorization": f"Bearer {user['token']}"}).status_code == 404
        assert client.post(service() + "/auth/login", json={"email": "ada@example.com", "password": "correct horse"}).status_code == 200


def test_reset_and_clock_do_not_require_authentication():
    """§3.3 and §3.4 Reset and clock control endpoints are enabled without authentication."""
    with httpx.Client() as client:
        response = client.post(service() + "/_test/reset", json={"now": "2026-03-01T09:00:00+00:00", "users": []})
        assert response.status_code == 204
        clock = client.post(service() + "/_test/clock", json={"now": "2026-03-01T09:00:01+00:00"})
        assert clock.status_code == 204


def test_concurrent_identical_create_requests_are_single_effect():
    """§7 and §11 Concurrent identical writes with the same key have one effect and replay the same result."""
    reset(httpx.Client())
    with httpx.Client() as client:
        token = signup(client)["token"]
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "concurrent"}
    def send():
        return httpx.post(service() + "/dossiers", headers=headers, json={"domain": "race.test"})
    with __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda _: send(), range(8)))
    assert all(r.status_code in (200, 202) for r in responses)
    assert len({r.json()["dossier_id"] for r in responses}) == 1
    assert sum(r.status_code == 202 for r in responses) == 1


def test_import_export_envelope_and_repeated_replacement():
    """§10 Export has a stable envelope and repeated import is replacement without duplication."""
    with httpx.Client() as client:
        reset(client)
        signup(client)
        snapshot = client.get(service() + "/_test/export").json()
        assert set(snapshot) >= {"track", "format_version", "state"}
        assert snapshot["track"] == "dossier" and snapshot["format_version"] == 1
        assert client.post(service() + "/_test/import", json=snapshot).status_code == 204
        assert client.post(service() + "/_test/import", json=snapshot).status_code == 204
        after = client.get(service() + "/_test/export").json()
        assert after["state"] == snapshot["state"]
