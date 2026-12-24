import pytest

from app.dal.entities import Settings
from app.errors import TenantLimitExceeded, ValidationError
from app.services.evaluation import evaluate
from app.catalog import Catalog
from app.validation import clean_regions, clean_tenants, is_flag_key, parse_state_change


class _NothingAdded:
    def list_settings(self):
        return Settings()


BUILT_IN = Catalog(_NothingAdded())


@pytest.mark.parametrize("status, tenants, expected", [
    ("OFF", [], (False, "OFF")),
    ("OFF", ["acme"], (False, "OFF")),
    ("ON", [], (True, "ON_FOR_EVERYONE")),
    ("ON", ["globex"], (True, "ON_FOR_EVERYONE")),
    ("TARGETED", ["acme"], (True, "TENANT_TARGETED")),
    ("TARGETED", ["ACME"], (False, "TENANT_NOT_TARGETED")),
    ("TARGETED", [], (False, "TENANT_NOT_TARGETED")),
])
def test_evaluate(status, tenants, expected):
    assert evaluate(status, tenants, "acme") == expected


@pytest.mark.parametrize("status, tenants, regions, region, expected", [
    ("TARGETED", [], ["eu"], "eu", (True, "REGION_TARGETED")),
    ("TARGETED", [], ["eu"], "us", (False, "TENANT_NOT_TARGETED")),
    ("TARGETED", [], ["eu"], None, (False, "TENANT_NOT_TARGETED")),
    ("TARGETED", [], [], "eu", (False, "TENANT_NOT_TARGETED")),
    ("TARGETED", ["acme"], ["eu"], "eu", (True, "TENANT_TARGETED")),
    ("TARGETED", ["acme"], ["eu"], "us", (True, "TENANT_TARGETED")),
    ("TARGETED", ["globex"], ["eu"], "eu", (True, "REGION_TARGETED")),
    ("ON", [], ["eu"], "us", (True, "ON_FOR_EVERYONE")),
    ("OFF", ["acme"], ["eu"], "eu", (False, "OFF")),
])
def test_evaluate_with_region(status, tenants, regions, region, expected):
    assert evaluate(status, tenants, "acme", regions, region) == expected


@pytest.mark.parametrize("key, valid", [
    ("a", True), ("new-checkout", True), ("a" * 64, True),
    ("", False), ("a" * 65, False), ("New", True), ("New-Search", True), ("a--b", False),
    ("-a", False), ("a-", False), ("a_b", False), ("a\n", False), (None, False),
])
def test_flag_key(key, valid):
    assert is_flag_key(key) is valid


def test_tenants_are_trimmed_and_deduplicated():
    assert clean_tenants([" globex ", "acme", "acme", "a.b_c:d-1"]) == ["a.b_c:d-1", "acme", "globex"]


@pytest.mark.parametrize("tenants", ["acme", None, [""], ["a b"], ["a" * 65], [1], [None]])
def test_invalid_tenants(tenants):
    with pytest.raises(ValidationError):
        clean_tenants(tenants)


def test_regions_are_sorted_and_deduplicated():
    assert clean_regions(["us", "eu", "us"], BUILT_IN) == ["eu", "us"]
    assert clean_regions([], BUILT_IN) == []


@pytest.mark.parametrize("regions", ["eu", None, {"eu": 1}, ["mars"], ["EU"], [" eu"], [""], [1], [None], [["eu"]]])
def test_invalid_regions(regions):
    with pytest.raises(ValidationError) as error:
        clean_regions(regions, BUILT_IN)
    assert set(error.value.details) == {"regions"}


def test_tenant_limit():
    ids = [f"t{i}" for i in range(1000)]
    assert len(clean_tenants(ids + ids)) == 1000
    with pytest.raises(TenantLimitExceeded):
        clean_tenants(ids + ["one-more"])


@pytest.mark.parametrize("body, field", [
    ([], "body"),
    ({"version": 1}, "body"),
    ({"status": "ON"}, "version"),
    ({"status": "ON", "version": 0}, "version"),
    ({"status": "ON", "version": True}, "version"),
    ({"status": "ON", "version": "1"}, "version"),
    ({"status": "ON", "version": 10**50}, "version"),
    ({"status": "on", "version": 1}, "status"),
    ({"status": None, "version": 1}, "status"),
    ({"status": [], "version": 1}, "status"),
    ({"tenants": None, "version": 1}, "tenants"),
    ({"regions": None, "version": 1}, "regions"),
    ({"regions": ["eu"]}, "version"),
    ({"status": "ON", "version": 1, "extra": 1}, "extra"),
])
def test_invalid_state_change(body, field):
    with pytest.raises(ValidationError) as error:
        parse_state_change(body, BUILT_IN)
    assert field in error.value.details


def test_state_change_keeps_omitted_fields_as_none():
    assert parse_state_change({"version": 2, "status": "OFF"}, BUILT_IN) == (2, "OFF", None, None)
    assert parse_state_change({"version": 2, "tenants": []}, BUILT_IN) == (2, None, [], None)
    assert parse_state_change({"version": 2, "regions": ["eu"]}, BUILT_IN) == (2, None, None, ["eu"])
