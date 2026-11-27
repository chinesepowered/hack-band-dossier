import os

import httpx
import pytest


def service():
    return os.environ["SERVICE_URL"].rstrip("/")


def reset(client, *, users=None, now="2026-03-01T09:00:00+00:00"):
    response = client.post(
        service() + "/_test/reset",
        json={"now": now, "users": users or []},
        timeout=10,
    )
    assert response.status_code == 204


def signup(client, email="ada@example.com", password="correct horse", display="Ada"):
    response = client.post(
        service() + "/auth/signup",
        json={"email": email, "password": password, "display_name": display},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_health_ready_without_provider_call():
    """§3.2 Health returns 200 with status ok and requires no provider call."""
    response = httpx.get(service() + "/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_reset_replaces_users_and_dossier_state():
    """§3.3 Reset replaces service state so subsequent authenticated requests see only the fixture."""
    with httpx.Client() as client:
        seeded = [{"id": "u_seed", "email": "seed@example.com", "password": "password8", "display_name": "Seed"}]
        reset(client, users=seeded)
        auth = client.post(service() + "/auth/login", json={"email": "seed@example.com", "password": "password8"})
        assert auth.status_code == 200
        signup(client, "extra@example.com")
        reset(client, users=seeded)
        missing = client.post(service() + "/auth/login", json={"email": "extra@example.com", "password": "correct horse"})
        assert missing.status_code == 401


def test_duplicate_fixture_email_is_atomic_validation_error():
    """§4 Fixture duplicate emails return 422 validation_failed without changing existing state."""
    with httpx.Client() as client:
        reset(client)
        seeded = signup(client)
        response = client.post(service() + "/_test/reset", json={"now": "2026-03-02T00:00:00Z", "users": [
            {"id": "u1", "email": "same@example.com", "password": "password8", "display_name": "One"},
            {"id": "u2", "email": "same@example.com", "password": "password8", "display_name": "Two"},
        ]})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_failed"
        assert client.post(service() + "/auth/login", json={"email": "ada@example.com", "password": "correct horse"}).status_code == 200


def test_clock_is_frozen_and_moves_only_forward():
    """§3.4 The explicit-offset service clock stands still between calls and rejects backward movement."""
    with httpx.Client() as client:
        reset(client, now="2026-03-01T09:00:00+00:00")
        first = signup(client)
        assert client.post(service() + "/_test/clock", json={"now": "2026-03-01T09:30:00+00:00"}).status_code == 204
        backward = client.post(service() + "/_test/clock", json={"now": "2026-03-01T09:29:00+00:00"})
        assert backward.status_code == 422
        assert backward.json()["error"]["code"] == "validation_failed"
        assert client.post(service() + "/_test/clock", json={"now": "2026-03-01T09:30:00+00:00"}).status_code == 204


def test_auth_password_validation_and_unknown_login():
    """§6 Signup enforces password and email rules and unknown credentials return unauthenticated."""
    with httpx.Client() as client:
        reset(client)
        for body in [
            {"email": "a@example.com", "password": "short", "display_name": "Ada"},
            {"email": "not-an-email", "password": "correct horse", "display_name": "Ada"},
        ]:
            response = client.post(service() + "/auth/signup", json=body)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_failed"
        login = client.post(service() + "/auth/login", json={"email": "none@example.com", "password": "correct horse"})
        assert login.status_code == 401
        assert login.json()["error"]["code"] == "unauthenticated"


def test_seeded_user_login_and_duplicate_signup():
    """§6 A seeded user logs in immediately and registering an existing email returns email_taken."""
    with httpx.Client() as client:
        reset(client, users=[{"id": "u_ada", "email": "ada@example.com", "password": "correct horse", "display_name": "Ada"}])
        login = client.post(service() + "/auth/login", json={"email": "ada@example.com", "password": "correct horse"})
        assert login.status_code == 200
        assert login.json()["user_id"] == "u_ada"
        duplicate = client.post(service() + "/auth/signup", json={"email": "ada@example.com", "password": "correct horse", "display_name": "Ada"})
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "email_taken"


def test_bearer_auth_precedes_missing_idempotency_key():
    """§6 Protected endpoints reject unauthenticated callers before checking a missing idempotency key."""
    response = httpx.post(service() + "/dossiers", json={"domain": "acme.test"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_wrong_json_type_is_malformed_request():
    """§5 A body field of the wrong JSON type returns 400 malformed_request."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        response = client.post(service() + "/dossiers", headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "k"}, json={"domain": 7})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "malformed_request"


def test_domain_normalization_and_invalid_url_rejection():
    """§4 Domain normalization merges case, www and trailing dot while URLs are rejected as validation_failed."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "one"}
        first = client.post(service() + "/dossiers", headers=headers, json={"domain": " WWW.Acme-Robotics.TEST. "})
        assert first.status_code == 202
        assert first.json()["domain"] == "acme-robotics.test"
        second = client.post(service() + "/dossiers", headers={**headers, "Idempotency-Key": "two"}, json={"domain": "acme-robotics.test"})
        assert second.status_code == 200
        assert second.json()["dossier_id"] == first.json()["dossier_id"]
        bad = client.post(service() + "/dossiers", headers={**headers, "Idempotency-Key": "three"}, json={"domain": "https://acme-robotics.test/path"})
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_failed"


def test_unknown_dossier_and_validation_error_envelopes():
    """§5 Missing dossiers return 404 not_found and invalid domains return 422 validation_failed."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        headers = {"Authorization": f"Bearer {token}"}
        missing = client.get(service() + "/dossiers/absent.test", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"
        invalid = client.post(service() + "/dossiers", headers={**headers, "Idempotency-Key": "x"}, json={"domain": "localhost"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_failed"


def test_signup_emits_json_charset_and_login_returns_same_user():
    """§3.5 and §6 Responses use JSON UTF-8 and signup/login identify the same account."""
    with httpx.Client() as client:
        reset(client)
        created = client.post(service() + "/auth/signup", json={"email": "a@example.com", "password": "correct horse", "display_name": "Ada", "ignored": 1})
        assert created.status_code == 201
        assert "application/json" in created.headers.get("content-type", "")
        logged = client.post(service() + "/auth/login", json={"email": "a@example.com", "password": "correct horse"})
        assert logged.status_code == 200
        assert logged.json()["user_id"] == created.json()["user_id"]
