"""Region targeting through the API."""
import pytest

STAGING = "/api/v1/flags/new-checkout/environments/staging"  # TARGETED at acme and globex


def evaluate(client, tenant="initech", **query):
    return client.get("/api/v1/evaluate", query_string={
        "flag_key": "new-checkout", "environment": "staging", "tenant_id": tenant, **query})


def bulk(client, **body):
    return client.post("/api/v1/evaluate/bulk", json={
        "environment": "staging", "tenant_id": "initech", "flag_keys": ["new-checkout", "dark-mode"], **body})


def staging(client):
    return client.get("/api/v1/flags/new-checkout").get_json()["environments"]["staging"]


def test_regions_only_update(client):
    response = client.patch(STAGING, json={"regions": ["us", "eu", "us"], "version": 1})
    assert response.status_code == 200
    body = response.get_json()
    assert (body["status"], body["tenants"], body["regions"], body["tenant_count"], body["version"]) == (
        "TARGETED", ["acme", "globex"], ["eu", "us"], 2, 2)
    assert staging(client)["regions"] == ["eu", "us"]


def test_evaluate_with_region(client):
    client.patch(STAGING, json={"regions": ["eu"], "version": 1})
    assert evaluate(client, region="eu").get_json() == {
        "flag_key": "new-checkout", "environment": "staging", "tenant_id": "initech", "region": "eu",
        "enabled": True, "reason": "REGION_TARGETED"}
    assert evaluate(client, region="us").get_json()["reason"] == "TENANT_NOT_TARGETED"
    assert evaluate(client, tenant="acme", region="eu").get_json()["reason"] == "TENANT_TARGETED"


def test_evaluate_without_region_is_unchanged(client):
    client.patch(STAGING, json={"regions": ["eu"], "version": 1})
    assert evaluate(client).get_json() == {
        "flag_key": "new-checkout", "environment": "staging", "tenant_id": "initech",
        "enabled": False, "reason": "TENANT_NOT_TARGETED"}


def test_bulk_evaluate_with_region(client):
    client.patch(STAGING, json={"regions": ["eu"], "version": 1})
    assert bulk(client, region="eu").get_json()["results"] == {"new-checkout": True, "dark-mode": True}
    assert bulk(client, region="us").get_json()["results"] == {"new-checkout": False, "dark-mode": True}
    assert bulk(client).get_json()["results"] == {"new-checkout": False, "dark-mode": True}


@pytest.mark.parametrize("region", ["mars", "EU", ""])
def test_invalid_region_in_query(client, region):
    response = evaluate(client, region=region)
    assert response.status_code == 400
    assert set(response.get_json()["error"]["details"]) == {"region"}


@pytest.mark.parametrize("region", ["mars", "", None, 1, ["eu"]])
def test_invalid_region_in_bulk(client, region):
    response = bulk(client, region=region)
    assert response.status_code == 400
    assert set(response.get_json()["error"]["details"]) == {"region"}


def test_invalid_regions_change_nothing(client):
    response = client.patch(STAGING, json={"regions": ["mars"], "version": 1})
    assert response.status_code == 400
    assert set(response.get_json()["error"]["details"]) == {"regions"}
    assert staging(client)["version"] == 1


def test_tenant_changes_keep_regions(client):
    client.patch(STAGING, json={"regions": ["eu"], "version": 1})
    assert client.post(f"{STAGING}/tenants", json={"tenant_ids": ["x"]}).get_json()["regions"] == ["eu"]
    assert client.delete(f"{STAGING}/tenants/x").get_json()["regions"] == ["eu"]
    body = client.patch(STAGING, json={"tenants": [], "version": 4}).get_json()
    assert (body["tenants"], body["regions"]) == ([], ["eu"])


@pytest.mark.parametrize("status, reason", [("ON", "ON_FOR_EVERYONE"), ("OFF", "OFF")])
def test_regions_are_kept_but_ignored(client, status, reason):
    client.patch(STAGING, json={"regions": ["eu"], "version": 1})
    assert client.patch(STAGING, json={"status": status, "version": 2}).get_json()["regions"] == ["eu"]
    assert evaluate(client, region="eu").get_json()["reason"] == reason
    client.patch(STAGING, json={"status": "TARGETED", "version": 3})
    assert evaluate(client, region="eu").get_json()["reason"] == "REGION_TARGETED"


def test_clear_regions(client):
    client.patch(STAGING, json={"regions": ["eu"], "version": 1})
    body = client.patch(STAGING, json={"regions": [], "version": 2}).get_json()
    assert (body["tenants"], body["regions"]) == (["acme", "globex"], [])
