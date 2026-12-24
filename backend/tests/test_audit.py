"""The audit log: one entry per change, written with the change."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from botocore.exceptions import ClientError

from app.errors import StorageUnavailable, VersionConflict

from conftest import sign_in

FLAGS = "/api/v1/flags"
CHECKOUT = f"{FLAGS}/new-checkout"
STAGING = f"{CHECKOUT}/environments/staging"


def history(client, key="new-checkout", **query):
    response = client.get(f"{FLAGS}/{key}/history", query_string=query)
    assert response.status_code == 200
    return response.get_json()


def latest(client, key="new-checkout"):
    return history(client, key)["items"][0]


def test_seeded_flags_have_a_creation_entry(client):
    [entry] = history(client)["items"]
    assert (entry["action"], entry["actor"], entry["env"], entry["before"]) == (
        "FLAG_CREATED", "system", None, None)
    assert entry["after"]["environments"]["staging"] == {
        "status": "TARGETED", "regions": [], "tenants_added": ["acme", "globex"]}


def test_state_change_records_only_tenant_differences(client):
    client.patch(STAGING, json={"status": "ON", "tenants": ["globex", "initech"], "regions": ["eu"], "version": 1})
    entry = latest(client)
    assert (entry["action"], entry["actor"], entry["env"]) == ("STATE_CHANGED", "test-user", "staging")
    assert entry["before"] == {"status": "TARGETED", "regions": []}
    assert entry["after"] == {"status": "ON", "regions": ["eu"]}
    assert (entry["tenants_added"], entry["tenants_removed"]) == (["initech"], ["acme"])


def test_region_only_change(client):
    client.patch(STAGING, json={"regions": ["us", "il"], "version": 1})
    client.patch(STAGING, json={"regions": [], "version": 2})
    entry = latest(client)
    assert (entry["before"]["regions"], entry["after"]["regions"]) == (["il", "us"], [])
    assert (entry["tenants_added"], entry["tenants_removed"]) == ([], [])


def test_tenant_endpoints_are_logged_once_per_change(client):
    for _ in range(2):  # the second request changes nothing
        client.post(f"{STAGING}/tenants", json={"tenant_ids": ["initech"]})
        client.delete(f"{STAGING}/tenants/acme")
    entries = history(client)["items"]
    assert [(e["tenants_added"], e["tenants_removed"]) for e in entries[:2]] == [
        ([], ["acme"]), (["initech"], [])]
    assert len(entries) == 3


def test_create_edit_delete_and_recreate(client):
    client.post(FLAGS, json={"key": "sso", "name": "SSO"})
    client.patch(f"{FLAGS}/sso", json={"name": "Single sign-on", "version": 1})
    client.post(f"{FLAGS}/sso/environments/dev/tenants", json={"tenant_ids": ["acme"]})
    assert client.delete(f"{FLAGS}/sso").status_code == 204

    deleted, added, edited, created = history(client, "sso")["items"]
    assert [e["action"] for e in (deleted, added, edited, created)] == [
        "FLAG_DELETED", "STATE_CHANGED", "FLAG_UPDATED", "FLAG_CREATED"]
    assert (edited["before"], edited["after"]) == ({"name": "SSO"}, {"name": "Single sign-on"})
    assert deleted["after"] is None
    assert deleted["before"]["name"] == "Single sign-on"
    assert deleted["before"]["environments"]["dev"] == {
        "status": "OFF", "regions": [], "tenants_removed": ["acme"]}

    client.post(FLAGS, json={"key": "sso", "name": "Again"})
    assert len(history(client, "sso")["items"]) == 5


def test_refused_changes_are_not_logged(client):
    client.patch(STAGING, json={"status": "ON", "version": 9})
    client.patch(CHECKOUT, json={"name": "x", "version": 9})
    client.post(FLAGS, json={"key": "new-checkout", "name": "Again"})
    client.delete(f"{FLAGS}/dark-mode")  # still on in prod
    sign_in(client.application, "product_user").patch(STAGING, json={"status": "ON", "version": 1})
    assert len(history(client)["items"]) == 1
    assert len(history(client, "dark-mode")["items"]) == 1


def test_parallel_writers_log_only_the_winner(repository):
    def update(_):
        try:
            repository.update_environment("dark-mode", "dev", 1, "OFF", None)
            return "ok"
        except VersionConflict:
            return "conflict"

    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(update, range(8))).count("ok") == 1
    assert len(repository.list_audit("dark-mode", 10)) == 2


def test_change_and_entry_succeed_or_fail_together(repository, monkeypatch):
    def broken(*args, **kwargs):
        # An item without a key is rejected, which cancels the whole transaction.
        return {"Put": {"TableName": repository.table, "Item": {"actor": {"S": "x"}}}}

    monkeypatch.setattr(repository, "_audit", broken)
    changes = [
        lambda: repository.update_environment("dark-mode", "prod", 1, "OFF", None),
        lambda: repository.update_metadata("dark-mode", 1, {"name": "Changed"}),
        lambda: repository.create_flag("sso", "SSO", "", ""),
        lambda: repository.delete_flag("new-checkout"),
    ]
    for change in changes:
        with pytest.raises((ClientError, StorageUnavailable)):
            change()
    assert repository.get_environment("dark-mode", "prod")["status"] == "ON"
    assert repository.get_flag("dark-mode")[0]["name"] == "Dark mode"
    assert repository.get_flag("sso") is None
    assert repository.get_flag("new-checkout") is not None


def test_returned_state_matches_the_stored_one(repository):
    returned = repository.update_environment("new-checkout", "staging", 1, "ON", ["b", "a"], ["eu"], "dana")
    assert returned == repository.get_environment("new-checkout", "staging")


def test_history_pages(client):
    for version in range(1, 6):
        client.patch(STAGING, json={"status": "OFF", "version": version})
    seen, cursor = [], None
    for _ in range(3):
        page = history(client, limit=2, **({"cursor": cursor} if cursor else {}))
        seen += [entry["id"] for entry in page["items"]]
        cursor = page["next_cursor"]
    assert cursor is None
    assert len(seen) == 6
    assert seen == sorted(seen, reverse=True)


@pytest.mark.parametrize("query", [{"limit": 0}, {"limit": 101}, {"cursor": "%%%"}, {"cursor": "YWJj"}])
def test_invalid_history_request(client, query):
    response = client.get(f"{CHECKOUT}/history", query_string=query)
    assert response.status_code == 400


def test_who_can_read_history(client, app):
    assert sign_in(app, "product_user").get(f"{CHECKOUT}/history").status_code == 200
    assert sign_in(app).get(f"{CHECKOUT}/history").status_code == 403
    assert app.test_client().get(f"{CHECKOUT}/history").status_code == 401
    assert history(client, "never-existed") == {"items": [], "next_cursor": None}
