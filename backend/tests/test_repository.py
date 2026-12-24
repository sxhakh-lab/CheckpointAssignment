from concurrent.futures import ThreadPoolExecutor

import pytest

from app.bootstrap import bootstrap
from app.config import Config
from app.errors import FlagAlreadyExists, FlagNotFound, StorageUnavailable, VersionConflict


def test_bootstrap_twice_changes_nothing(config, repository):
    repository.update_environment("dark-mode", "prod", 1, "OFF", None)
    before = repository.client.scan(TableName=config.table_name)["Items"]
    bootstrap(config)
    after = repository.client.scan(TableName=config.table_name)["Items"]
    order = lambda item: (item["PK"]["S"], item["SK"]["S"])
    assert len(before) == 17  # three flags (four items and an audit entry each), the update's entry, the seed marker
    assert sorted(before, key=order) == sorted(after, key=order)


def test_deleted_seed_flag_does_not_return(config, repository):
    for sk in ("META", "ENV#dev", "ENV#staging", "ENV#prod"):
        repository.client.delete_item(
            TableName=config.table_name, Key={"PK": {"S": "FLAG#dark-mode"}, "SK": {"S": sk}})
    bootstrap(config)
    assert repository.get_flag("dark-mode") is None


def test_interrupted_seed_is_completed_without_overwriting(config, repository):
    repository.update_environment("dark-mode", "prod", 1, "OFF", None)
    repository.client.delete_item(
        TableName=config.table_name, Key={"PK": {"S": "SYSTEM"}, "SK": {"S": "SEED"}})
    bootstrap(config)
    assert repository.is_seeded()
    assert repository.get_environment("dark-mode", "prod")["status"] == "OFF"


def test_create_existing_flag(repository):
    with pytest.raises(FlagAlreadyExists):
        repository.create_flag("dark-mode", "Other", "", "")
    assert repository.get_flag("dark-mode")[0]["name"] == "Dark mode"


def test_update_never_creates_items(repository):
    with pytest.raises(FlagNotFound):
        repository.update_environment("missing", "prod", 1, "ON", None)
    assert repository.get_environment("missing", "prod") is None


def test_parallel_updates_have_one_winner(repository):
    def update(_):
        try:
            repository.update_environment("dark-mode", "prod", 1, "OFF", None)
            return "ok"
        except VersionConflict:
            return "conflict"

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(update, range(8)))
    assert results.count("ok") == 1
    assert repository.get_environment("dark-mode", "prod")["version"] == 2


def test_index_does_not_contain_tenants_or_regions(config, repository):
    repository.update_environment("new-checkout", "staging", 1, None, None, ["eu"])
    items = repository.client.scan(TableName=config.table_name, IndexName="GSI1")["Items"]
    assert len(items) == 12
    assert not any("tenants" in item or "regions" in item for item in items)


def test_empty_lists_are_removed_together(config, repository):
    repository.update_environment("new-checkout", "staging", 1, None, None, ["il", "eu"])

    def stored():
        return repository.client.get_item(TableName=config.table_name, Key={
            "PK": {"S": "FLAG#new-checkout"}, "SK": {"S": "ENV#staging"}})["Item"]

    assert sorted(stored()["regions"]["SS"]) == ["eu", "il"]
    state = repository.update_environment("new-checkout", "staging", 2, None, [], [])
    assert (state["tenants"], state["regions"], state["tenant_count"]) == ([], [], 0)
    assert not {"tenants", "regions"} & stored().keys()


def test_list_follows_pagination(repository):
    # Long owner values push the index query over DynamoDB's 1 MB page size.
    for i in range(12):
        repository.create_flag(f"big-{i:02}", "Big", "", "x" * 100_000)
    keys = [meta["key"] for meta, _ in repository.list_flags()]
    assert len(keys) == 15
    assert keys == sorted(keys)


def test_bootstrap_gives_up_when_storage_is_unreachable():
    config = Config(dynamodb_endpoint="http://127.0.0.1:1", create_table=True)
    with pytest.raises(StorageUnavailable):
        bootstrap(config, retry_seconds=0)
