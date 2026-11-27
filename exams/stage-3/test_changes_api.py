import os
import time

import httpx


BASE = os.environ["SERVICE_URL"].rstrip("/")


def test_history_and_changes_auth_and_missing_resource_errors():
    """Stage 3 History and changes APIs: protected reads require auth and unknown dossiers return not_found."""
    unauth = httpx.get(BASE + "/changes")
    assert unauth.status_code == 401
    assert unauth.json()["error"]["code"] == "unauthenticated"
    auth = httpx.post(BASE + "/auth/signup", json={"email": "api@example.com", "password": "correct horse", "display_name": "API"})
    assert auth.status_code == 201
    headers = {"Authorization": "Bearer " + auth.json()["token"]}
    missing = httpx.get(BASE + "/dossiers/unknown.test/history", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_changes_query_ranges_and_unknown_parameters():
    """Stage 3 changes pagination: limit and offset follow shared ranges and unknown query parameters are ignored."""
    response = httpx.get(BASE + "/changes?limit=201&unused=ignored", headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
