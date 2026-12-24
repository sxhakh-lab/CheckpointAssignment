import pytest

from app import create_app
from app.config import Config

from conftest import sign_in

PROD = "/api/v1/flags/new-checkout/environments/prod"


def error_code(response):
    return response.get_json()["error"]["code"]


def evaluate(client, tenant="acme", flag="new-checkout", env="prod"):
    return client.get("/api/v1/evaluate",
                      query_string={"flag_key": flag, "environment": env, "tenant_id": tenant})


def test_healthz(client):
    assert client.get("/healthz").status_code == 200


def test_list(client):
    response = client.get("/api/v1/flags")
    assert response.status_code == 200
    body = response.get_json()
    assert body["next_cursor"] is None
    assert [flag["key"] for flag in body["items"]] == ["beta-reports", "dark-mode", "new-checkout"]
    assert body["items"][2] == {
        "key": "new-checkout", "name": "New checkout", "owner": "payments", "version": 1,
        "environments": {
            "dev": {"status": "ON", "tenant_count": 0, "version": 1},
            "staging": {"status": "TARGETED", "tenant_count": 2, "version": 1},
            "prod": {"status": "OFF", "tenant_count": 0, "version": 1},
        },
    }


def test_details(client):
    body = client.get("/api/v1/flags/new-checkout").get_json()
    created_at = body["created_at"]
    assert body == {
        "key": "new-checkout", "name": "New checkout", "description": "Redesigned checkout flow",
        "owner": "payments", "created_at": created_at, "updated_at": created_at, "updated_by": "system", "version": 1,
        "environments": {
            "dev": {"status": "ON", "tenants": [], "regions": [], "tenant_count": 0,
                    "version": 1, "updated_at": created_at,
                    "updated_by": "system"},
            "staging": {"status": "TARGETED", "tenants": ["acme", "globex"], "regions": [],
                        "tenant_count": 2, "version": 1, "updated_at": created_at,
                    "updated_by": "system"},
            "prod": {"status": "OFF", "tenants": [], "regions": [], "tenant_count": 0,
                    "version": 1, "updated_at": created_at,
                    "updated_by": "system"},
        },
    }


@pytest.mark.parametrize("key", ["missing", "Not_A_Key", "a" * 3000])
def test_details_of_unknown_flag(client, key):
    response = client.get(f"/api/v1/flags/{key}")
    assert (response.status_code, error_code(response)) == (404, "FLAG_NOT_FOUND")


def test_missing_environment_item_is_shown_as_off(client, config, repository):
    repository.client.delete_item(
        TableName=config.table_name, Key={"PK": {"S": "FLAG#dark-mode"}, "SK": {"S": "ENV#prod"}})
    assert client.get("/api/v1/flags/dark-mode").get_json()["environments"]["prod"]["status"] == "OFF"
    assert client.get("/api/v1/flags").status_code == 200


def test_change_state_and_keep_list_when_off(client):
    response = client.patch(PROD, json={"status": "TARGETED", "tenants": ["globex", "acme"], "version": 1})
    assert response.status_code == 200
    body = response.get_json()
    updated_at = body.pop("updated_at")
    assert updated_at.endswith("Z")
    assert body == {"environment": "prod", "status": "TARGETED", "tenants": ["acme", "globex"],
                    "regions": [], "tenant_count": 2, "version": 2, "updated_by": "test-user"}
    assert evaluate(client, "acme").get_json() == {
        "flag_key": "new-checkout", "environment": "prod", "tenant_id": "acme",
        "enabled": True, "reason": "TENANT_TARGETED"}
    assert evaluate(client, "initech").get_json()["enabled"] is False

    body = client.patch(PROD, json={"status": "OFF", "version": 2}).get_json()
    assert body["tenants"] == ["acme", "globex"]
    assert evaluate(client, "acme").get_json()["reason"] == "OFF"

    body = client.patch(PROD, json={"status": "TARGETED", "version": 3}).get_json()
    assert body["tenants"] == ["acme", "globex"]
    assert evaluate(client, "acme").get_json()["enabled"] is True


def test_clear_tenants(client):
    url = "/api/v1/flags/new-checkout/environments/staging"
    body = client.patch(url, json={"tenants": [], "version": 1}).get_json()
    assert (body["status"], body["tenants"], body["tenant_count"]) == ("TARGETED", [], 0)
    assert client.get("/api/v1/flags/new-checkout").get_json()["environments"]["staging"]["tenants"] == []


def test_full_tenant_list_fits(client):
    tenants = [f"{i:04}".ljust(64, "x") for i in range(1000)]
    response = client.patch(PROD, json={"tenants": tenants, "version": 1})
    assert response.status_code == 200
    assert client.get("/api/v1/flags/new-checkout").get_json()["environments"]["prod"]["tenants"] == tenants


def test_version_conflict(client):
    client.patch(PROD, json={"status": "ON", "version": 1})
    response = client.patch(PROD, json={"status": "OFF", "version": 1})
    assert (response.status_code, error_code(response)) == (409, "VERSION_CONFLICT")
    assert response.get_json()["error"]["details"] == {"current_version": 2}
    assert evaluate(client).get_json()["enabled"] is True


def test_environments_have_independent_versions(client):
    client.patch(PROD, json={"status": "ON", "version": 1})
    dev = PROD.replace("prod", "dev")
    assert client.patch(dev, json={"status": "OFF", "version": 1}).status_code == 200


@pytest.mark.parametrize("url, code", [
    ("/api/v1/flags/missing/environments/prod", "FLAG_NOT_FOUND"),
    ("/api/v1/flags/new-checkout/environments/qa", "ENVIRONMENT_NOT_FOUND"),
])
def test_change_unknown_target(client, url, code):
    response = client.patch(url, json={"status": "ON", "version": 1})
    assert (response.status_code, error_code(response)) == (404, code)


@pytest.mark.parametrize("request_args, status, code", [
    ({"json": {"status": "MAYBE", "version": 1}}, 400, "VALIDATION_ERROR"),
    ({"json": {"tenants": [f"t{i}" for i in range(1001)], "version": 1}}, 400, "TENANT_LIMIT_EXCEEDED"),
    ({"data": "{oops", "content_type": "application/json"}, 400, "VALIDATION_ERROR"),
    ({"data": "status=ON"}, 400, "VALIDATION_ERROR"),
    ({"data": b"x" * (256 * 1024 + 1), "content_type": "application/json"}, 413, "PAYLOAD_TOO_LARGE"),
])
def test_bad_state_change(client, request_args, status, code):
    response = client.patch(PROD, **request_args)
    assert (response.status_code, error_code(response)) == (status, code)


def test_evaluate_errors(client):
    response = client.get("/api/v1/evaluate")
    assert response.status_code == 400
    assert set(response.get_json()["error"]["details"]) == {"flag_key", "environment", "tenant_id"}
    assert evaluate(client, env="qa").status_code == 400
    response = evaluate(client, flag="typo-flag")
    assert (response.status_code, error_code(response)) == (404, "FLAG_NOT_FOUND")


def test_evaluation_is_not_cached(client):
    assert evaluate(client).headers["Cache-Control"] == "no-store"


def test_unknown_paths(client):
    for response in (client.get("/api/v1/nope"), client.post("/api/nope"), client.get("/api")):
        assert (response.status_code, error_code(response)) == (404, "NOT_FOUND")
    assert b"<title>ui" in client.get("/").data
    assert b"<title>ui" in client.get("/flags/new-checkout").data
    assert client.get("/assets/missing.js").status_code == 404


def test_storage_unavailable():
    app = create_app(Config(dynamodb_endpoint="http://127.0.0.1:1", session_secret="test",
                            session_cookie_secure=False))
    client = sign_in(app, "product_user")
    response = client.get("/api/v1/flags")
    assert (response.status_code, error_code(response)) == (503, "STORAGE_UNAVAILABLE")


def test_unexpected_error_is_generic(client, monkeypatch):
    def fail(*_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(client.application.extensions["flags"], "get_flag", fail)
    response = client.get("/api/v1/flags/dark-mode")
    assert (response.status_code, error_code(response)) == (500, "INTERNAL_ERROR")
    assert b"secret" not in response.data
