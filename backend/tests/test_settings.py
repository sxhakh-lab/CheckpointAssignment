"""Environments and regions added by a manager."""
import pytest
from conftest import sign_in

from app.errors import SettingsChanged
from app.keys import main as keys

SETTINGS = "/api/v1/settings"
FLAG = "/api/v1/flags/new-checkout"  # seeded before anything is added


def add(client, kind, name):
    return client.post(f"{SETTINGS}/{kind}s", json={"name": name})


def evaluate(client, env, **query):
    return client.get("/api/v1/evaluate", query_string={
        "flag_key": "new-checkout", "environment": env, "tenant_id": "acme", **query})


def test_built_in_ones_are_listed(client):
    assert client.get(SETTINGS).json == {
        "environments": ["dev", "staging", "prod"], "regions": ["eu", "il", "us"]}


def test_manager_adds_environments_and_regions(client):
    assert add(client, "environment", "qa").status_code == 201
    assert add(client, "environment", "demo").status_code == 201
    assert add(client, "region", "ap").status_code == 201
    assert client.get(SETTINGS).json == {
        "environments": ["dev", "staging", "prod", "qa", "demo"], "regions": ["ap", "eu", "il", "us"]}


@pytest.mark.parametrize("role", ["developer", "product_user"])
@pytest.mark.parametrize("kind", ["environment", "region"])
def test_others_cannot_add(app, role, kind):
    client = sign_in(app, role)
    assert add(client, kind, "qa").status_code == 403
    assert client.get(SETTINGS).status_code == 200


@pytest.mark.parametrize("kind,name", [("environment", "prod"), ("region", "eu"), ("environment", "qa")])
def test_duplicates_are_refused(client, kind, name):
    add(client, "environment", "qa")
    response = add(client, kind, name)
    assert response.status_code == 409
    assert response.json["error"]["code"] == "ALREADY_EXISTS"


@pytest.mark.parametrize("name", ["", "QA", "a b", "a#b", "-a", "a" * 21, 5, None])
def test_invalid_names_are_refused(client, name):
    assert add(client, "environment", name).status_code == 400


def test_the_number_of_environments_is_limited(client):
    for number in range(7):
        assert add(client, "environment", f"e{number}").status_code == 201
    assert add(client, "environment", "one-more").status_code == 400
    # A flag still fits in one transaction.
    assert client.post("/api/v1/flags", json={"key": "full", "name": "Full"}).status_code == 201
    assert client.delete("/api/v1/flags/full").status_code == 204


def test_existing_flag_is_off_in_a_new_environment(client):
    add(client, "environment", "qa")
    state = client.get(FLAG).json["environments"]["qa"]
    assert (state["status"], state["version"]) == ("OFF", 1)
    listed = client.get("/api/v1/flags?search=new-checkout").json["items"][0]
    assert listed["environments"]["qa"] == {"status": "OFF", "tenant_count": 0, "version": 1}
    assert evaluate(client, "qa").json["reason"] == "OFF"
    bulk = client.post("/api/v1/evaluate/bulk", json={
        "environment": "qa", "tenant_id": "acme", "flag_keys": ["new-checkout", "missing"]})
    assert bulk.json == {"results": {"new-checkout": False}, "not_found": ["missing"]}


def test_existing_flag_can_be_changed_in_a_new_environment(client):
    add(client, "environment", "qa")
    add(client, "region", "ap")
    response = client.patch(f"{FLAG}/environments/qa",
                            json={"status": "TARGETED", "regions": ["ap"], "version": 1})
    assert response.status_code == 200
    assert response.json["version"] == 2
    assert evaluate(client, "qa", region="ap").json["reason"] == "REGION_TARGETED"
    assert client.get(FLAG).json["environments"]["qa"]["regions"] == ["ap"]
    assert client.get(f"{FLAG}/history").json["items"][0]["env"] == "qa"


def test_tenants_can_be_added_in_a_new_environment(client):
    add(client, "environment", "qa")
    response = client.post(f"{FLAG}/environments/qa/tenants", json={"tenant_ids": ["acme"]})
    assert response.json["tenants"] == ["acme"]


def test_a_missing_flag_stays_missing(client, repository):
    add(client, "environment", "qa")
    response = client.patch("/api/v1/flags/missing/environments/qa", json={"status": "ON", "version": 1})
    assert response.status_code == 404
    assert repository.get_environment("missing", "qa") is None


def test_new_flags_include_added_environments_and_can_be_deleted(client):
    add(client, "environment", "qa")
    created = client.post("/api/v1/flags", json={"key": "fresh", "name": "Fresh"})
    assert created.json["environments"]["qa"]["updated_at"] is not None
    assert client.delete("/api/v1/flags/fresh").status_code == 204
    # Nothing is left behind, so the key can be used again.
    assert client.post("/api/v1/flags", json={"key": "fresh", "name": "Fresh"}).status_code == 201


def test_who_changes_an_added_environment(app):
    add(sign_in(app, "manager"), "environment", "qa")
    body = {"status": "ON", "version": 1}
    assert sign_in(app, "product_user").patch(f"{FLAG}/environments/qa", json=body).status_code == 403
    assert sign_in(app, "manager").patch(f"{FLAG}/environments/qa", json=body).status_code == 200


def test_unknown_environment_is_refused(client):
    assert client.patch(f"{FLAG}/environments/qa", json={"status": "ON", "version": 1}).status_code == 404
    assert evaluate(client, "qa").status_code == 400


def test_a_key_can_be_created_for_an_added_environment(client, config, monkeypatch):
    monkeypatch.setattr("app.keys.Config.from_env", lambda: config)
    with pytest.raises(SystemExit):
        keys(["create", "--app", "billing", "--env", "qa"])
    add(client, "environment", "qa")
    assert keys(["create", "--app", "billing", "--env", "qa"]) == 0


def test_deleting_an_environment_removes_its_state_and_keys(client, config, repository, monkeypatch, capsys):
    monkeypatch.setattr("app.keys.Config.from_env", lambda: config)
    add(client, "environment", "qa")
    client.patch(f"{FLAG}/environments/qa", json={"status": "ON", "version": 1})
    keys(["create", "--app", "billing", "--env", "qa"])
    token = capsys.readouterr().out.split("Key: ")[1].split()[0]

    response = client.delete(f"{SETTINGS}/environments/qa")
    assert response.json["environments"] == ["dev", "staging", "prod"]
    assert "qa" not in client.get(FLAG).json["environments"]
    stored = repository.client.get_item(
        TableName=repository.table, Key={"PK": {"S": "FLAG#new-checkout"}, "SK": {"S": "ENV#qa"}})
    assert "Item" not in stored
    entry = client.get(f"{FLAG}/history").json["items"][0]
    assert (entry["action"], entry["env"]) == ("ENVIRONMENT_DELETED", "qa")

    # Added again, it starts from nothing.
    add(client, "environment", "qa")
    assert client.get(FLAG).json["environments"]["qa"]["status"] == "OFF"
    assert repository.get_api_key(token.split("_")[1])["revoked_at"]


def test_unknown_environment_cannot_be_deleted(client):
    assert client.delete(f"{SETTINGS}/environments/missing").status_code == 404


@pytest.mark.parametrize("name", ["dev", "staging", "prod"])
def test_built_in_environments_can_be_deleted_and_added_again(client, name):
    client.patch(f"{FLAG}/environments/prod", json={"status": "ON", "version": 1})
    assert client.delete(f"{SETTINGS}/environments/{name}").status_code == 200
    assert client.delete(f"{SETTINGS}/environments/{name}").status_code == 404
    assert name not in client.get(SETTINGS).json["environments"]
    assert name not in client.get(FLAG).json["environments"]
    assert evaluate(client, name).status_code == 400
    assert client.post("/api/v1/flags", json={"key": "fresh", "name": "Fresh"}).status_code == 201

    assert add(client, "environment", name).status_code == 201
    assert client.get(SETTINGS).json["environments"] == ["dev", "staging", "prod"]
    assert client.get(FLAG).json["environments"][name]["status"] == "OFF"
    assert evaluate(client, name).json["reason"] == "OFF"
    response = client.patch(f"{FLAG}/environments/{name}", json={"status": "ON", "version": 1})
    assert response.status_code == 200


def test_a_flag_that_was_on_in_prod_can_be_deleted_once_prod_is_gone(client):
    assert client.delete("/api/v1/flags/dark-mode").status_code == 409
    client.delete(f"{SETTINGS}/environments/prod")
    assert client.delete("/api/v1/flags/dark-mode").status_code == 204


def test_all_environments_can_be_deleted(client):
    for name in ("dev", "staging", "prod"):
        assert client.delete(f"{SETTINGS}/environments/{name}").status_code == 200
    assert client.get(FLAG).json["environments"] == {}
    assert client.post("/api/v1/flags", json={"key": "fresh", "name": "Fresh"}).status_code == 201


def test_only_a_manager_deletes_environments(app):
    add(sign_in(app, "manager"), "environment", "qa")
    assert sign_in(app, "developer").delete(f"{SETTINGS}/environments/qa").status_code == 403


def test_keys_with_upper_case_letters(client):
    created = client.post("/api/v1/flags", json={"key": "New-Search", "name": "New search"})
    assert created.status_code == 201
    listed = client.get("/api/v1/flags?search=new-se").json["items"]
    assert [flag["key"] for flag in listed] == ["New-Search"]
    assert client.get("/api/v1/flags/new-search").status_code == 404  # case-sensitive
    assert client.post("/api/v1/flags", json={"key": "NEW", "name": "x"}).status_code == 400


@pytest.mark.parametrize("name", ["eu", "ap"])
def test_deleting_a_region_removes_it_from_every_flag(client, name):
    if name == "ap":
        add(client, "region", name)
    client.patch(f"{FLAG}/environments/prod",
                 json={"status": "TARGETED", "regions": [name, "us"], "tenants": ["x"], "version": 1})

    assert client.delete(f"{SETTINGS}/regions/{name}").status_code == 200
    assert name not in client.get(SETTINGS).json["regions"]
    state = client.get(FLAG).json["environments"]["prod"]
    assert (state["regions"], state["tenants"], state["version"]) == (["us"], ["x"], 3)
    entry = client.get(f"{FLAG}/history").json["items"][0]
    assert entry["after"]["regions"] == ["us"]
    assert evaluate(client, "prod", region=name).status_code == 400
    body = {"regions": [name], "version": 3}
    assert client.patch(f"{FLAG}/environments/prod", json=body).status_code == 400
    assert client.delete(f"{SETTINGS}/regions/{name}").status_code == 404

    # Added again, no flag targets it.
    assert add(client, "region", name).status_code == 201
    assert client.get(FLAG).json["environments"]["prod"]["regions"] == ["us"]
    assert client.patch(f"{FLAG}/environments/prod", json=body).status_code == 200


def test_a_region_deleted_during_a_change_is_not_stored(client, repository):
    client.delete(f"{SETTINGS}/regions/eu")
    with pytest.raises(SettingsChanged):
        repository.update_environment("new-checkout", "dev", 1, None, None, ["eu"])


def test_only_a_manager_deletes_regions(app):
    assert sign_in(app, "developer").delete(f"{SETTINGS}/regions/eu").status_code == 403
