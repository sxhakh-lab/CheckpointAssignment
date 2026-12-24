"""Listing, tenant add/remove, flag lifecycle and bulk evaluation."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.errors import FlagEnabledInProd, FlagNotFound
from app.dal.repository import Repository

from conftest import sign_in

FLAGS = "/api/v1/flags"
STAGING = f"{FLAGS}/new-checkout/environments/staging"


def error_code(response):
    return response.get_json()["error"]["code"]


def keys(response):
    return [flag["key"] for flag in response.get_json()["items"]]


# --- list ----------------------------------------------------------------

def test_search(client):
    assert keys(client.get(FLAGS, query_string={"search": " CHECK "})) == ["new-checkout"]
    assert keys(client.get(FLAGS, query_string={"search": "e"})) == ["beta-reports", "dark-mode", "new-checkout"]
    assert keys(client.get(FLAGS, query_string={"search": "nothing"})) == []


def test_paging_survives_deletion_of_the_cursor_flag(client):
    first = client.get(FLAGS, query_string={"limit": 2})
    assert keys(first) == ["beta-reports", "dark-mode"]
    client.patch(f"{FLAGS}/dark-mode/environments/prod", json={"status": "OFF", "version": 1})
    assert client.delete(f"{FLAGS}/dark-mode").status_code == 204
    second = client.get(FLAGS, query_string={"limit": 2, "cursor": first.get_json()["next_cursor"]})
    assert keys(second) == ["new-checkout"]
    assert second.get_json()["next_cursor"] is None


def test_exactly_full_page_has_no_cursor(client):
    assert client.get(FLAGS, query_string={"limit": 3}).get_json()["next_cursor"] is None


@pytest.mark.parametrize("query", [
    {"limit": 0}, {"limit": 101}, {"limit": "x"}, {"limit": ""}, {"limit": "٣"},
    {"search": "a" * 65}, {"cursor": "%%%"}, {"cursor": "a"}, {"cursor": "é"}, {"cursor": "_-8"},
])
def test_invalid_listing(client, query):
    response = client.get(FLAGS, query_string=query)
    assert response.status_code == 400
    assert set(response.get_json()["error"]["details"]) == set(query)


# --- tenants -------------------------------------------------------------

def test_add_tenants_is_idempotent_and_keeps_status(client):
    for _ in range(2):
        response = client.post(f"{STAGING}/tenants", json={"tenant_ids": ["initech", "acme"]})
        body = response.get_json()
        assert response.status_code == 200
        assert (body["status"], body["tenants"], body["version"]) == (
            "TARGETED", ["acme", "globex", "initech"], 2)


def test_remove_tenant_is_idempotent(client):
    for _ in range(2):
        body = client.delete(f"{STAGING}/tenants/acme").get_json()
        assert (body["environment"], body["tenants"], body["version"]) == ("staging", ["globex"], 2)
    body = client.delete(f"{STAGING}/tenants/globex").get_json()
    assert (body["status"], body["tenants"], body["tenant_count"]) == ("TARGETED", [], 0)


@pytest.mark.parametrize("body", [
    {}, {"tenant_ids": []}, {"tenant_ids": ["a b"]}, {"tenant_ids": "acme"},
    {"tenant_ids": [f"t{i}" for i in range(101)]}, {"tenant_ids": ["a"], "x": 1},
])
def test_invalid_add(client, body):
    assert client.post(f"{STAGING}/tenants", json=body).status_code == 400


def test_tenant_errors(client):
    assert client.delete(f"{STAGING}/tenants/a%20b").status_code == 400
    missing = f"{FLAGS}/missing/environments/prod/tenants"
    assert error_code(client.post(missing, json={"tenant_ids": ["a"]})) == "FLAG_NOT_FOUND"
    assert error_code(client.delete(f"{missing}/a")) == "FLAG_NOT_FOUND"
    bad_env = f"{FLAGS}/new-checkout/environments/qa/tenants"
    assert error_code(client.post(bad_env, json={"tenant_ids": ["a"]})) == "ENVIRONMENT_NOT_FOUND"


def test_add_respects_total_limit(client):
    client.patch(STAGING, json={"tenants": [f"t{i}" for i in range(1000)], "version": 1})
    assert client.post(f"{STAGING}/tenants", json={"tenant_ids": ["t0"]}).status_code == 200
    response = client.post(f"{STAGING}/tenants", json={"tenant_ids": ["extra"]})
    assert error_code(response) == "TENANT_LIMIT_EXCEEDED"


def test_parallel_adds_lose_nothing(client):
    def add(i):
        # A 409 is allowed once the server's own retries run out.
        while True:
            response = sign_in(client.application, "developer").post(
                f"{STAGING}/tenants", json={"tenant_ids": [f"t{i}"]})
            if response.status_code != 409:
                return response.status_code

    with ThreadPoolExecutor(6) as pool:
        assert set(pool.map(add, range(18))) == {200}
    tenants = client.get(f"{FLAGS}/new-checkout").get_json()["environments"]["staging"]["tenants"]
    assert set(tenants) == {"acme", "globex", *(f"t{i}" for i in range(18))}


# --- lifecycle -----------------------------------------------------------

def test_create(client):
    response = client.post(FLAGS, json={"key": "sso", "name": "  SSO  "})
    assert response.status_code == 201
    assert response.headers["Location"].endswith("/api/v1/flags/sso")
    body = response.get_json()
    assert (body["name"], body["description"], body["owner"], body["version"]) == ("SSO", "", "", 1)
    assert [env["status"] for env in body["environments"].values()] == ["OFF"] * 3
    assert client.get(f"{FLAGS}/sso").get_json() == body
    response = client.post(FLAGS, json={"key": "sso", "name": "Again"})
    assert (response.status_code, error_code(response)) == (409, "FLAG_ALREADY_EXISTS")


@pytest.mark.parametrize("change, field", [
    ({"key": "Bad Key"}, "key"), ({"key": "new"}, "key"), ({"name": "   "}, "name"), ({"name": None}, "name"),
    ({"name": "x" * 101}, "name"), ({"description": "x" * 501}, "description"),
    ({"owner": 5}, "owner"), ({"version": 1}, "version"),
])
def test_invalid_create(client, change, field):
    response = client.post(FLAGS, json={"key": "ok", "name": "Ok", **change})
    assert response.status_code == 400
    assert set(response.get_json()["error"]["details"]) == {field}


def test_edit(client):
    url = f"{FLAGS}/new-checkout"
    body = client.patch(url, json={"name": "Checkout 2", "owner": "", "version": 1}).get_json()
    assert (body["name"], body["owner"], body["description"], body["version"]) == (
        "Checkout 2", "", "Redesigned checkout flow", 2)
    assert body["environments"]["prod"]["version"] == 1
    response = client.patch(url, json={"name": "Stale", "version": 1})
    assert error_code(response) == "VERSION_CONFLICT"
    assert response.get_json()["error"]["message"] == "This flag was changed by someone else."


def test_edit_errors(client):
    url = f"{FLAGS}/new-checkout"
    assert client.patch(url, json={"version": 1}).status_code == 400
    response = client.patch(url, json={"key": "other", "version": 1})
    assert "key" in response.get_json()["error"]["details"]
    assert client.patch(f"{FLAGS}/missing", json={"name": "x", "version": 1}).status_code == 404


def test_delete(client):
    response = client.delete(f"{FLAGS}/dark-mode")  # on in prod
    assert (response.status_code, error_code(response)) == (409, "FLAG_ENABLED_IN_PROD")
    assert client.get(f"{FLAGS}/dark-mode").status_code == 200

    assert client.delete(f"{FLAGS}/new-checkout").status_code == 204
    assert client.get(f"{FLAGS}/new-checkout").status_code == 404
    assert client.delete(f"{FLAGS}/new-checkout").status_code == 404


def test_reused_key_starts_clean(client):
    client.delete(f"{FLAGS}/new-checkout")
    body = client.post(FLAGS, json={"key": "new-checkout", "name": "Again"}).get_json()
    assert body["environments"]["staging"]["tenants"] == []


def test_delete_racing_with_state_change(config, repository):
    """Either the delete wins and nothing remains, or prod is on and everything remains."""
    outcomes = set()
    for i in range(10):
        key = f"race-{i}"
        repository.create_flag(key, "Race", "", "")

        def turn_on():
            try:
                repository.update_environment(key, "prod", 1, "ON", None)
                return "on"
            except FlagNotFound:
                return "gone"

        def delete():
            try:
                Repository(config).delete_flag(key)
                return "deleted"
            except FlagEnabledInProd:
                return "kept"

        with ThreadPoolExecutor(2) as pool:
            on, deleted = pool.submit(turn_on), pool.submit(delete)
            outcome = (on.result(), deleted.result())
        items = repository.client.query(
            TableName=config.table_name, KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues={":pk": {"S": f"FLAG#{key}"}})["Count"]
        outcomes.add((*outcome, items))
    assert outcomes <= {("on", "kept", 4), ("gone", "deleted", 0)}


# --- bulk evaluation -----------------------------------------------------

def test_bulk_evaluate(client):
    response = client.post("/api/v1/evaluate/bulk", json={
        "environment": "staging", "tenant_id": "acme",
        "flag_keys": ["new-checkout", "typo-flag", "beta-reports", "new-checkout"]})
    assert response.status_code == 200
    assert response.get_json() == {
        "results": {"new-checkout": True, "beta-reports": False}, "not_found": ["typo-flag"]}


def test_bulk_evaluate_hundred_flags(client):
    flag_keys = ["dark-mode"] + [f"missing-{i}" for i in range(99)]
    body = {"environment": "prod", "tenant_id": "acme", "flag_keys": flag_keys}
    response = client.post("/api/v1/evaluate/bulk", json=body).get_json()
    assert response["results"] == {"dark-mode": True}
    assert response["not_found"] == flag_keys[1:]
    body["flag_keys"] = flag_keys + ["one-more"]
    assert client.post("/api/v1/evaluate/bulk", json=body).status_code == 400


def test_invalid_bulk_evaluate(client):
    response = client.post("/api/v1/evaluate/bulk", json={"flag_keys": ["Bad Key"], "environment": []})
    assert set(response.get_json()["error"]["details"]) == {"environment", "tenant_id", "flag_keys"}
