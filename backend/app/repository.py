"""All DynamoDB access. No other module may use boto3."""
import functools
import random
import time
import uuid
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from .config import Config
from .errors import (
    EnvironmentNotFound,
    FlagAlreadyExists,
    FlagEnabledInProd,
    FlagNotFound,
    StorageUnavailable,
    SettingsChanged,
    VersionConflict,
)
from .validation import ENVIRONMENTS, REGIONS

INDEX = "GSI1"
INDEX_PK = "FLAGS"
SEED_MARKER = {"PK": "SYSTEM", "SK": "SEED"}

_UNAVAILABLE_CODES = {
    "InternalServerError",
    "ProvisionedThroughputExceededException",
    "RequestLimitExceeded",
    "ServiceUnavailable",
    "ThrottlingException",
    "TransactionConflictException",  # another transaction holds the item
}
ATTEMPTS = 3

BUILT_IN = {"environment": ENVIRONMENTS, "region": REGIONS}
# Where it is recorded that a built-in one was deleted.
REMOVED = {"environment": "removed", "region": "removed-region"}

_serializer = TypeSerializer()
_deserializer = TypeDeserializer()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dump(item: dict) -> dict:
    return {name: _serializer.serialize(value) for name, value in item.items()}


def _load(item: dict) -> dict:
    return {name: _deserializer.deserialize(value) for name, value in item.items()}


def _code(error: ClientError) -> str:
    return error.response["Error"]["Code"]


def _audit_state(state: dict) -> dict:
    """What an audit entry keeps of an environment. Tenants are stored as changes only."""
    return {"status": state["status"], "regions": sorted(state.get("regions", ()))}


def backoff(attempt: int) -> None:
    """Sleep briefly, with jitter so that competing writers spread out."""
    time.sleep(random.uniform(0.01, 0.05) * 2**attempt)


def _translate_outages(method):
    """Turn connection problems and throttling into StorageUnavailable."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if status >= 500 or _code(error) in _UNAVAILABLE_CODES:
                raise StorageUnavailable() from error
            raise
        except BotoCoreError as error:
            raise StorageUnavailable() from error

    return wrapper


def _untouched() -> dict:
    """An environment that a flag was never changed in since it was added. It has no item yet."""
    return {"status": "OFF", "tenants": [], "regions": [], "tenant_count": 0, "version": 1,
            "updated_at": None, "updated_by": None}


def _environment(item: dict) -> dict:
    return {
        "status": item["status"],
        "tenants": sorted(item.get("tenants", ())),  # DynamoDB can't store an empty set
        "regions": sorted(item.get("regions", ())),
        "tenant_count": int(item["tenant_count"]),
        "version": int(item["version"]),
        "updated_at": item["updated_at"],
        "updated_by": item.get("updated_by"),  # missing on items from before sign-in existed
    }


class Repository:
    def __init__(self, config: Config):
        self.table = config.table_name
        self.client = boto3.client(
            "dynamodb",
            region_name=config.aws_region,
            endpoint_url=config.dynamodb_endpoint,
            config=BotoConfig(
                connect_timeout=1,
                read_timeout=2,
                retries={"mode": "standard", "total_max_attempts": 3},
                max_pool_connections=20,
            ),
        )

    # --- table -----------------------------------------------------------

    @_translate_outages
    def create_table(self) -> bool:
        """Create the table and index. Return False if the table already exists."""
        try:
            self.client.create_table(
                TableName=self.table,
                BillingMode="PAY_PER_REQUEST",
                AttributeDefinitions=[
                    {"AttributeName": name, "AttributeType": "S"}
                    for name in ("PK", "SK", "GSI1PK", "GSI1SK")
                ],
                KeySchema=[
                    {"AttributeName": "PK", "KeyType": "HASH"},
                    {"AttributeName": "SK", "KeyType": "RANGE"},
                ],
                GlobalSecondaryIndexes=[{
                    "IndexName": INDEX,
                    "KeySchema": [
                        {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                        {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                    ],
                    # `tenants` and `regions` are left out on purpose: it keeps the index small.
                    "Projection": {
                        "ProjectionType": "INCLUDE",
                        "NonKeyAttributes": [
                            "entity", "flag_key", "env", "name", "owner", "status",
                            "tenant_count", "version", "updated_at", "updated_by",
                        ],
                    },
                }],
            )
            created = True
        except ClientError as error:
            if _code(error) != "ResourceInUseException":
                raise
            created = False
        self.client.get_waiter("table_exists").wait(
            TableName=self.table, WaiterConfig={"Delay": 1, "MaxAttempts": 30}
        )
        return created

    # --- seed marker -----------------------------------------------------

    @_translate_outages
    def is_seeded(self) -> bool:
        result = self.client.get_item(TableName=self.table, Key=_dump(SEED_MARKER), ConsistentRead=True)
        return "Item" in result

    @_translate_outages
    def mark_seeded(self) -> None:
        self.client.put_item(TableName=self.table, Item=_dump({**SEED_MARKER, "seeded_at": now()}))

    # --- added environments and regions ----------------------------------

    @_translate_outages
    def list_settings(self) -> dict[str, list[str]]:
        """Added "environment" and "region" names in the order they were added,
        and the built-in ones that were removed, under the names in REMOVED."""
        items = self._query(
            ConsistentRead=True,
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues=_dump({":pk": "SETTINGS"}),
        )
        settings = {kind: [] for kind in (*BUILT_IN, *REMOVED.values())}
        for item in sorted(items, key=lambda item: (item["created_at"], item["name"])):
            settings[item["kind"]].append(item["name"])
        return settings

    @_translate_outages
    def add_setting(self, kind: str, name: str, actor: str) -> bool:
        """Return False if it already exists."""
        # A removed built-in one comes back by forgetting that it was removed.
        if name in BUILT_IN[kind]:
            return self._delete_setting(REMOVED[kind], name)
        return self._put_setting(kind, name, actor)

    @_translate_outages
    def remove_setting(self, kind: str, name: str, actor: str = "system") -> bool:
        """Return False if it was removed already, or never existed."""
        if name in BUILT_IN[kind]:
            return self._put_setting(REMOVED[kind], name, actor)
        return self._delete_setting(kind, name)

    def _put_setting(self, kind: str, name: str, actor: str) -> bool:
        try:
            self.client.put_item(
                TableName=self.table,
                Item=_dump({"PK": "SETTINGS", "SK": f"{kind}#{name}", "kind": kind, "name": name,
                            "created_at": datetime.now(timezone.utc).isoformat(), "created_by": actor}),
                ConditionExpression="attribute_not_exists(PK)")
            return True
        except ClientError as error:
            if _code(error) != "ConditionalCheckFailedException":
                raise
            return False

    def _delete_setting(self, kind: str, name: str) -> bool:
        result = self.client.delete_item(
            TableName=self.table, Key=_dump({"PK": "SETTINGS", "SK": f"{kind}#{name}"}),
            ReturnValues="ALL_OLD")
        return "Attributes" in result

    @_translate_outages
    def purge_environment(self, env: str, actor: str) -> None:
        """Delete every flag's state in a removed environment, and revoke its API keys.

        Otherwise an environment added again under the same name would get them back.
        """
        for item in self._scan("SK = :sk", {":sk": f"ENV#{env}"}):
            self._delete_state_item(item, actor)
        for item in self._scan("begins_with(PK, :prefix) AND env = :env",
                               {":prefix": "APIKEY#", ":env": env}):
            if "revoked_at" not in item:
                self.revoke_api_key(item["PK"].removeprefix("APIKEY#"))

    def _delete_state_item(self, item: dict, actor: str) -> None:
        """Delete one state item, with an audit entry."""
        key = _dump({"PK": item["PK"], "SK": item["SK"]})
        for attempt in range(ATTEMPTS):
            before = _audit_state(item)
            removed = sorted(item.get("tenants", ()))
            audit = self._audit(item["flag_key"], actor, "ENVIRONMENT_DELETED", env=item["env"],
                                before=before, tenants_removed=removed)
            delete = {"TableName": self.table, "Key": key, **self._unchanged(item)}
            if not self._transact([{"Delete": delete}, audit]):
                return
            # Changed since it was read.
            backoff(attempt)
            result = self.client.get_item(TableName=self.table, Key=key, ConsistentRead=True)
            if "Item" not in result:
                return
            item = _load(result["Item"])
        raise StorageUnavailable()

    @_translate_outages
    def purge_region(self, region: str, actor: str) -> None:
        """Remove a deleted region from every flag, so that adding it again targets nothing."""
        items = self._scan("begins_with(SK, :env) AND contains(#regions, :region)",
                           {":env": "ENV#", ":region": region}, {"#regions": "regions"})
        for item in items:
            self._remove_region(item["flag_key"], item["env"], region, actor)

    def _remove_region(self, key: str, env: str, region: str, actor: str) -> None:
        for attempt in range(ATTEMPTS):
            current = self.get_stored_environment(key, env)
            if current is None or region not in current["regions"]:
                return
            remaining = [other for other in current["regions"] if other != region]
            try:
                self.update_environment(key, env, current["version"], None, None, remaining, actor)
                return
            except FlagNotFound:
                return
            except VersionConflict:
                if attempt == ATTEMPTS - 1:
                    raise
                backoff(attempt)

    def _scan(self, condition: str, values: dict, names: dict | None = None) -> list[dict]:
        """Reads the whole table, so only for rare administration."""
        pages = self.client.get_paginator("scan").paginate(
            TableName=self.table, FilterExpression=condition,
            ExpressionAttributeValues=_dump(values), ConsistentRead=True,
            **({"ExpressionAttributeNames": names} if names else {}))
        return [_load(item) for page in pages for item in page["Items"]]

    def _not_deleted(self, kind: str, name: str) -> dict:
        """A transaction condition: the environment or region hasn't been deleted."""
        stored, condition = ((REMOVED[kind], "attribute_not_exists(PK)") if name in BUILT_IN[kind]
                             else (kind, "attribute_exists(PK)"))
        return {"ConditionCheck": {
            "TableName": self.table, "Key": _dump({"PK": "SETTINGS", "SK": f"{stored}#{name}"}),
            "ConditionExpression": condition}}

    # --- flags -----------------------------------------------------------

    @_translate_outages
    def create_flag(self, key: str, name: str, description: str, owner: str,
                    environments: dict[str, tuple[str, list[str]]] | None = None,
                    actor: str = "system", env_names: tuple[str, ...] = ENVIRONMENTS) -> None:
        """Create the flag's items atomically. Environments default to OFF."""
        timestamp = now()
        common = {"PK": f"FLAG#{key}", "GSI1PK": INDEX_PK, "flag_key": key,
                  "updated_at": timestamp, "updated_by": actor, "version": 1}
        items = [{
            **common, "SK": "META", "GSI1SK": f"{key}#META", "entity": "FLAG",
            "name": name, "description": description, "owner": owner, "created_at": timestamp,
        }]
        for env in env_names:
            status, tenants = (environments or {}).get(env, ("OFF", []))
            item = {
                **common, "SK": f"ENV#{env}", "GSI1SK": f"{key}#ENV#{env}", "entity": "STATE",
                "env": env, "status": status, "tenant_count": len(set(tenants)),
            }
            if tenants:
                item["tenants"] = set(tenants)
            items.append(item)
        snapshot = {"name": name, "description": description, "owner": owner, "environments": {}}
        for item in items[1:]:
            state = _audit_state(item)
            if "tenants" in item:
                state["tenants_added"] = sorted(item["tenants"])
            snapshot["environments"][item["env"]] = state
        failed = self._transact([
            {"Put": {"TableName": self.table, "Item": _dump(item),
                     "ConditionExpression": "attribute_not_exists(PK)"}}
            for item in items
        ] + [self._audit(key, actor, "FLAG_CREATED", after=snapshot)]
          + [self._not_deleted("environment", env) for env in env_names])
        if failed:
            if failed[0] < len(items):
                raise FlagAlreadyExists()
            raise SettingsChanged()

    @_translate_outages
    def update_metadata(self, key: str, expected_version: int, changes: dict[str, str],
                        actor: str = "system") -> None:
        """Change name, description and/or owner."""
        current = self._current(key, "META", "flag", expected_version)
        names = {"#version": "version", "#updated_at": "updated_at", "#updated_by": "updated_by"}
        values = {":one": 1, ":now": now(), ":actor": actor}
        sets = ["#version = #version + :one", "#updated_at = :now", "#updated_by = :actor"]
        for field, value in changes.items():
            sets.append(f"#{field} = :{field}")
            names[f"#{field}"] = field
            values[f":{field}"] = value
        audit = self._audit(key, actor, "FLAG_UPDATED",
                            before={field: current[field] for field in changes}, after=changes)
        self._versioned_update(current, "flag", "SET " + ", ".join(sets), names, values, audit)

    @_translate_outages
    def delete_flag(self, key: str, actor: str = "system") -> None:
        """Delete the flag's items atomically, only if prod is OFF."""
        pk = f"FLAG#{key}"
        settings = self.list_settings()
        env_names = [*(env for env in ENVIRONMENTS if env not in settings["removed"]),
                     *settings["environment"]]
        for attempt in range(ATTEMPTS):
            if attempt:
                backoff(attempt)
            items = {item["SK"]: item for item in self._query(
                ConsistentRead=True,
                KeyConditionExpression="PK = :pk",
                ExpressionAttributeValues=_dump({":pk": pk}),
            )}
            if "META" not in items:
                raise FlagNotFound()
            # A missing prod item counts as OFF, so a damaged flag can still be deleted.
            if "prod" in env_names and items.get("ENV#prod", {}).get("status", "OFF") != "OFF":
                raise FlagEnabledInProd()

            meta = items["META"]
            before = {"name": meta["name"], "description": meta["description"],
                      "owner": meta["owner"], "environments": {}}
            operations = []
            # Also any item of an environment that is being deleted.
            for sk in dict.fromkeys(("META", *(f"ENV#{env}" for env in env_names), *items)):
                item = items.get(sk)
                delete = {"TableName": self.table, "Key": _dump({"PK": pk, "SK": sk})}
                # Fails if the item changed after it was read, so `before` is what gets deleted.
                if item:
                    delete.update(self._unchanged(item))
                else:
                    delete["ConditionExpression"] = "attribute_not_exists(PK)"
                operations.append({"Delete": delete})
                if item and sk != "META":
                    state = _audit_state(item)
                    if item.get("tenants"):
                        state["tenants_removed"] = sorted(item["tenants"])
                    before["environments"][item["env"]] = state
            operations.append(self._audit(key, actor, "FLAG_DELETED", before=before))
            failed = self._transact(operations)
            if not failed:
                return
        raise VersionConflict(int(meta["version"]), "flag")

    @_translate_outages
    def get_flag(self, key: str) -> tuple[dict, dict[str, dict]] | None:
        """Return (metadata, environments), or None if the flag doesn't exist."""
        items = self._query(
            ConsistentRead=True,
            KeyConditionExpression="PK = :pk",
            ExpressionAttributeValues=_dump({":pk": f"FLAG#{key}"}),
        )
        meta, environments = None, {}
        for item in items:
            if item["SK"] == "META":
                meta = {
                    "key": key, "name": item["name"], "description": item["description"],
                    "owner": item["owner"], "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                    "updated_by": item.get("updated_by"), "version": int(item["version"]),
                }
            else:
                environments[item["env"]] = _environment(item)
        return (meta, environments) if meta else None

    @_translate_outages
    def list_flags(self) -> list[tuple[dict, dict[str, dict]]]:
        """Return (metadata, environments) summaries, sorted by key."""
        items = self._query(
            IndexName=INDEX,
            KeyConditionExpression="GSI1PK = :pk",
            ExpressionAttributeValues=_dump({":pk": INDEX_PK}),
        )
        metas, environments = {}, {}
        for item in items:
            key = item["flag_key"]
            if item["entity"] == "FLAG":
                metas[key] = {"key": key, "name": item["name"], "owner": item["owner"],
                              "version": int(item["version"])}
            else:
                environments.setdefault(key, {})[item["env"]] = {
                    "status": item["status"], "tenant_count": int(item["tenant_count"]),
                    "version": int(item["version"]),
                }
        return [(metas[key], environments.get(key, {})) for key in sorted(metas)]

    def get_stored_environment(self, key: str, env: str) -> dict | None:
        result = self.client.get_item(
            TableName=self.table,
            Key=_dump({"PK": f"FLAG#{key}", "SK": f"ENV#{env}"}),
            ConsistentRead=True,
        )
        return _environment(_load(result["Item"])) if "Item" in result else None

    @_translate_outages
    def get_environment(self, key: str, env: str) -> dict | None:
        """Off if the flag has no item for the environment yet, None if there is no flag."""
        stored = self.get_stored_environment(key, env)
        if stored:
            return stored
        if self._batch_get([(key, "META")]):
            return _untouched()
        return None

    @_translate_outages
    def get_environments(self, env: str, keys: list[str]) -> dict[str, dict]:
        """State of up to 100 distinct flags in one environment. Unknown flags are left out."""
        found = {item["flag_key"]: _environment(item)
                 for item in self._batch_get([(key, f"ENV#{env}") for key in keys])}
        missing = [key for key in keys if key not in found]
        if missing:
            metas = self._batch_get([(key, "META") for key in missing])
            found.update({item["flag_key"]: _untouched() for item in metas})
        return found

    def _batch_get(self, keys: list[tuple[str, str]]) -> list[dict]:
        """Items for up to 100 distinct (flag key, sort key) pairs, leaving out missing ones."""
        items = []
        pending = {self.table: {
            "Keys": [_dump({"PK": f"FLAG#{key}", "SK": sk}) for key, sk in keys],
            "ConsistentRead": True,
        }}
        for attempt in range(ATTEMPTS):
            if attempt:
                backoff(attempt)
            result = self.client.batch_get_item(RequestItems=pending)
            items.extend(map(_load, result["Responses"].get(self.table, [])))
            pending = result.get("UnprocessedKeys")
            if not pending:
                return items
        raise StorageUnavailable()

    @_translate_outages
    def update_environment(self, key: str, env: str, expected_version: int,
                           status: str | None, tenants: list[str] | None,
                           regions: list[str] | None = None, actor: str = "system") -> dict:
        """Change one state item. None keeps the stored status, tenants or regions."""
        if self.get_stored_environment(key, env) is None:
            self._add_state_item(key, env)
        current = self._current(key, f"ENV#{env}", "environment", expected_version)
        updated = {**current, "version": expected_version + 1, "updated_at": now(), "updated_by": actor}
        sets = ["#version = #version + :one", "#updated_at = :now", "#updated_by = :actor"]
        removes = []
        names = {"#version": "version", "#updated_at": "updated_at", "#updated_by": "updated_by"}
        values = {":one": 1, ":now": updated["updated_at"], ":actor": actor}
        if status is not None:
            sets.append("#status = :status")
            names["#status"] = "status"
            values[":status"] = updated["status"] = status
        if tenants is not None:
            sets.append("#tenant_count = :tenant_count")
            names["#tenant_count"] = "tenant_count"
            names["#tenants"] = "tenants"
            values[":tenant_count"] = updated["tenant_count"] = len(set(tenants))
            if tenants:
                sets.append("#tenants = :tenants")
                values[":tenants"] = updated["tenants"] = set(tenants)
            else:
                removes.append("#tenants")
                updated.pop("tenants", None)
        if regions is not None:
            names["#regions"] = "regions"
            if regions:
                sets.append("#regions = :regions")
                values[":regions"] = updated["regions"] = set(regions)
            else:
                removes.append("#regions")
                updated.pop("regions", None)
        expression = "SET " + ", ".join(sets)
        if removes:
            expression += " REMOVE " + ", ".join(removes)

        old, new = set(current.get("tenants", ())), set(updated.get("tenants", ()))
        audit = self._audit(key, actor, "STATE_CHANGED", env=env,
                            before=_audit_state(current), after=_audit_state(updated),
                            tenants_added=sorted(new - old), tenants_removed=sorted(old - new))
        # Regions being added must still exist when the change is written.
        checks = [self._not_deleted("region", region)
                  for region in sorted(set(regions or ()) - set(current.get("regions", ())))]
        self._versioned_update(current, "environment", expression, names, values, audit, checks)
        return _environment(updated)

    def _add_state_item(self, key: str, env: str) -> None:
        """Store the OFF state of an environment, if the flag has none yet."""
        timestamp = now()
        item = {
            "PK": f"FLAG#{key}", "SK": f"ENV#{env}", "GSI1PK": INDEX_PK, "GSI1SK": f"{key}#ENV#{env}",
            "entity": "STATE", "flag_key": key, "env": env, "status": "OFF", "tenant_count": 0,
            "version": 1, "updated_at": timestamp,
        }
        # Otherwise a failed condition means the item is there already, or the flag isn't;
        # the caller sees which.
        failed = self._transact([
            {"ConditionCheck": {"TableName": self.table, "Key": _dump({"PK": f"FLAG#{key}", "SK": "META"}),
                                "ConditionExpression": "attribute_exists(PK)"}},
            {"Put": {"TableName": self.table, "Item": _dump(item),
                     "ConditionExpression": "attribute_not_exists(PK)"}},
            self._not_deleted("environment", env),
        ])
        if 2 in failed:
            raise EnvironmentNotFound()

    def _current(self, key: str, sk: str, subject: str, expected_version: int) -> dict:
        """The stored item, if it is at the expected version."""
        result = self.client.get_item(
            TableName=self.table, Key=_dump({"PK": f"FLAG#{key}", "SK": sk}), ConsistentRead=True)
        if "Item" not in result:
            raise FlagNotFound()
        item = _load(result["Item"])
        if item["version"] != expected_version:
            raise VersionConflict(int(item["version"]), subject)
        return item

    @staticmethod
    def _unchanged(item: dict) -> dict:
        """A condition that holds while the item is as it was read."""
        # `updated_at` too: a flag deleted and created again starts over at version 1.
        return {
            "ConditionExpression": "#version = :expected AND #updated_at = :read_at",
            "ExpressionAttributeNames": {"#version": "version", "#updated_at": "updated_at"},
            "ExpressionAttributeValues": _dump(
                {":expected": item["version"], ":read_at": item["updated_at"]}),
        }

    def _versioned_update(self, current: dict, subject: str, expression: str,
                          names: dict, values: dict, audit: dict, checks: list[dict] = []) -> None:
        """Update the item and write the audit entry, if the item is still `current`."""
        condition = self._unchanged(current)
        key = _dump({"PK": current["PK"], "SK": current["SK"]})
        update = {
            "TableName": self.table,
            "Key": key,
            "UpdateExpression": expression,
            # Also false when the item is missing, so an update never creates one.
            "ConditionExpression": condition["ConditionExpression"],
            "ExpressionAttributeNames": {**names, **condition["ExpressionAttributeNames"]},
            "ExpressionAttributeValues": {**_dump(values), **condition["ExpressionAttributeValues"]},
        }
        try:
            failed = self._transact([{"Update": update}, audit, *checks])
        except StorageUnavailable:
            failed = []
            # Competing writers can use up the retries; report that as the conflict it is.
            stored = self.client.get_item(TableName=self.table, Key=key, ConsistentRead=True)
            if "Item" in stored and _load(stored["Item"])["version"] == current["version"]:
                raise
        else:
            if not failed:
                return
            if failed[0] > 0:  # the item is unchanged, so a check failed
                raise SettingsChanged()
        stored = self.client.get_item(TableName=self.table, Key=key, ConsistentRead=True)
        if "Item" not in stored:
            raise FlagNotFound()
        raise VersionConflict(int(_load(stored["Item"])["version"]), subject)

    def _transact(self, operations: list[dict]) -> list[int]:
        """Run a transaction. Return the positions of failed conditions; empty means success."""
        for attempt in range(ATTEMPTS):
            if attempt:
                backoff(attempt)
            try:
                self.client.transact_write_items(TransactItems=operations)
                return []
            except ClientError as error:
                codes = [reason.get("Code") for reason in error.response.get("CancellationReasons", [])]
                failed = [i for i, code in enumerate(codes) if code == "ConditionalCheckFailed"]
                if failed:
                    return failed
                if "TransactionConflict" not in codes:
                    raise
        raise StorageUnavailable()

    # --- audit log -------------------------------------------------------

    def _audit(self, key: str, actor: str, action: str, **details) -> dict:
        """The put for one audit entry, to include in the transaction that makes the change."""
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        entry = {
            "PK": f"AUDIT#{key}", "SK": f"{timestamp}#{uuid.uuid4().hex[:8]}",
            "timestamp": timestamp, "actor": actor, "action": action,
            **{name: value for name, value in details.items() if value not in (None, [])},
        }
        return {"Put": {"TableName": self.table, "Item": _dump(entry)}}

    @_translate_outages
    def list_audit(self, key: str, limit: int, before: str | None = None) -> list[dict]:
        """Up to `limit` entries, newest first, older than the entry with sort key `before`."""
        query = {
            "TableName": self.table,
            "KeyConditionExpression": "PK = :pk",
            "ExpressionAttributeValues": _dump({":pk": f"AUDIT#{key}"}),
            "ScanIndexForward": False,
            "ConsistentRead": True,
        }
        if before:
            query["ExclusiveStartKey"] = _dump({"PK": f"AUDIT#{key}", "SK": before})
        entries = []
        # A page also ends at 1 MB, so keep reading until there are enough.
        while len(entries) < limit:
            page = self.client.query(**query, Limit=limit - len(entries))
            entries.extend(map(_load, page["Items"]))
            if "LastEvaluatedKey" not in page:
                break
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return entries

    # --- API keys --------------------------------------------------------

    @_translate_outages
    def put_api_key(self, key_id: str, key_hash: str, app: str, env: str) -> None:
        self.client.put_item(TableName=self.table, Item=_dump({
            "PK": f"APIKEY#{key_id}", "SK": "META", "type": "SECRET",
            "hash": key_hash, "app": app, "env": env, "created_at": now(),
        }))

    @_translate_outages
    def get_api_key(self, key_id: str) -> dict | None:
        result = self.client.get_item(
            TableName=self.table, Key=_dump({"PK": f"APIKEY#{key_id}", "SK": "META"}), ConsistentRead=True)
        if "Item" not in result:
            return None
        item = _load(result["Item"])
        return {"id": key_id, "hash": item["hash"], "app": item["app"], "env": item["env"],
                "revoked_at": item.get("revoked_at")}

    @_translate_outages
    def revoke_api_key(self, key_id: str) -> bool:
        """Return False if the key doesn't exist."""
        try:
            self.client.update_item(
                TableName=self.table, Key=_dump({"PK": f"APIKEY#{key_id}", "SK": "META"}),
                UpdateExpression="SET revoked_at = :now", ConditionExpression="attribute_exists(PK)",
                ExpressionAttributeValues=_dump({":now": now()}))
            return True
        except ClientError as error:
            if _code(error) != "ConditionalCheckFailedException":
                raise
            return False

    def _query(self, **kwargs) -> list[dict]:
        pages = self.client.get_paginator("query").paginate(TableName=self.table, **kwargs)
        return [_load(item) for page in pages for item in page["Items"]]
