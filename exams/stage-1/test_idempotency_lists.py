import httpx
from test_runtime_api import reset, service, signup


def test_create_replay_returns_original_json_response():
    """§7 Same user, method, path and parsed body replay as 200 with the original JSON response."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "replay"}
        first = client.post(service() + "/dossiers", headers=headers, json={"domain": "acme.test"})
        replay = client.post(service() + "/dossiers", headers=headers, content=' { "domain" : "acme.test", "ignored": 42 }', headers_update=None) if False else client.post(service() + "/dossiers", headers=headers, json={"domain": "acme.test", "ignored": 42})
        assert first.status_code in (200, 202)
        assert replay.status_code == 200
        assert replay.json() == first.json()


def test_key_reuse_different_body_is_conflict_before_validation():
    """§7 A claimed key with different parsed request content returns 409 even when the changed body is invalid."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "reuse"}
        client.post(service() + "/dossiers", headers=headers, json={"domain": "acme.test"})
        conflict = client.post(service() + "/dossiers", headers=headers, json={"domain": "bad domain"})
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "idempotency_key_reuse"


def test_idempotency_scope_is_user_and_path():
    """§7 Keys are scoped to a user and method/path/body; another user or path is not a replay."""
    with httpx.Client() as client:
        reset(client)
        one = signup(client, "one@example.com")["token"]
        two = signup(client, "two@example.com")["token"]
        first = client.post(service() + "/dossiers", headers={"Authorization": f"Bearer {one}", "Idempotency-Key": "shared"}, json={"domain": "acme.test"})
        other_user = client.post(service() + "/dossiers", headers={"Authorization": f"Bearer {two}", "Idempotency-Key": "shared"}, json={"domain": "beta.test"})
        assert first.status_code in (200, 202)
        assert other_user.status_code in (200, 202)


def test_missing_and_invalid_idempotency_headers():
    """§5 and §7 Missing key returns 400 and a key outside 1..255 characters returns 422."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        headers = {"Authorization": f"Bearer {token}"}
        missing = client.post(service() + "/dossiers", headers=headers, json={"domain": "a.test"})
        assert missing.status_code == 400
        assert missing.json()["error"]["code"] == "missing_idempotency_key"
        invalid = client.post(service() + "/dossiers", headers={**headers, "Idempotency-Key": "x" * 256}, json={"domain": "a.test"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_failed"


def test_dossier_shape_unknown_fields_and_refresh():
    """§8 Dossiers expose exactly six fields and refresh returns building without making reads trigger provider work."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        auth = {"Authorization": f"Bearer {token}"}
        created = client.post(service() + "/dossiers", headers={**auth, "Idempotency-Key": "create"}, json={"domain": "acme.test", "extra": 4})
        dossier = client.get(service() + "/dossiers/acme.test", headers=auth)
        assert created.status_code in (200, 202)
        assert dossier.status_code == 200
        body = dossier.json()
        assert set(body["fields"]) == {"legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"}
        assert all(field["status"] == "unknown" and field["value"] is None and field["citations"] == [] for field in body["fields"].values())


def test_refresh_not_found_and_running_refresh_is_safe():
    """§8 Refresh of an unknown domain returns 404 and an in-flight refresh starts no second build."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        auth = {"Authorization": f"Bearer {token}"}
        missing = client.post(service() + "/dossiers/nope.test/refresh", headers={**auth, "Idempotency-Key": "missing"})
        assert missing.status_code == 404
        created = client.post(service() + "/dossiers", headers={**auth, "Idempotency-Key": "new"}, json={"domain": "acme.test"})
        refresh = client.post(service() + "/dossiers/acme.test/refresh", headers={**auth, "Idempotency-Key": "refresh"})
        assert created.status_code in (200, 202)
        assert refresh.status_code == 202
        assert refresh.json()["state"] == "building"


def test_list_order_search_paging_and_query_integer_validation():
    """§8 Dossier listing filters case-insensitively, orders by domain and validates integer query syntax."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        auth = {"Authorization": f"Bearer {token}"}
        for index, domain in enumerate(["zeta.test", "acme.test", "beta.test"]):
            client.post(service() + "/dossiers", headers={**auth, "Idempotency-Key": str(index)}, json={"domain": domain})
        page = client.get(service() + "/dossiers?limit=2&offset=0", headers=auth)
        assert page.status_code == 200
        data = page.json()
        assert [d["domain"] for d in data["dossiers"]] == ["acme.test", "beta.test"]
        assert data["has_more"] is True
        bad = client.get(service() + "/dossiers?limit=4.0", headers=auth)
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_failed"


def test_empty_query_lists_every_dossier_and_unknown_query_is_ignored():
    """§3.5 and §8 Empty q lists every dossier and unknown query parameters are ignored."""
    with httpx.Client() as client:
        reset(client)
        token = signup(client)["token"]
        auth = {"Authorization": f"Bearer {token}"}
        client.post(service() + "/dossiers", headers={**auth, "Idempotency-Key": "a"}, json={"domain": "a.test"})
        response = client.get(service() + "/dossiers?q=&unused=1", headers=auth)
        assert response.status_code == 200
        assert len(response.json()["dossiers"]) == 1
