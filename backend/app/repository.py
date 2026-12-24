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
    FlagAlreadyExists,
    FlagEnabledInProd,
    FlagNotFound,
    StorageUnavailable,
    VersionConflict,
)
from .validation import ENVIRONMENTS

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

    # --- flags -----------------------------------------------------------

    @_translate_outages
    def create_flag(self, key: str, name: str, description: str, owner: str,
                    environments: dict[str, tuple[str, list[str]]] | None = None,
                    actor: str = "system") -> None:
        """Create the flag's four items atomically. Environments default to OFF."""
        timestamp = now()
        common = {"PK": f"FLAG#{key}", "GSI1PK": INDEX_PK, "flag_key": key,
                  "updated_at": timestamp, "updated_by": actor, "version": 1}
        items = [{
            **common, "SK": "META", "GSI1SK": f"{key}#META", "entity": "FLAG",
            "name": name, "description": description, "owner": owner, "created_at": timestamp,
        }]
        for env in ENVIRONMENTS:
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
        ] + [self._audit(key, actor, "FLAG_CREATED", after=snapshot)])
        if failed:
            raise FlagAlreadyExists()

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
        """Delete the flag's four items atomically, only if prod is OFF."""
        pk = f"FLAG#{key}"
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
            if items.get("ENV#prod", {}).get("status", "OFF") != "OFF":
                raise FlagEnabledInProd()

            meta = items["META"]
            before = {"name": meta["name"], "description": meta["description"],
                      "owner": meta["owner"], "environments": {}}
            operations = []
            for sk in ("META", *(f"ENV#{env}" for env in ENVIRONMENTS)):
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

    @_translate_outages
    def get_environment(self, key: str, env: str) -> dict | None:
        result = self.client.get_item(
            TableName=self.table,
            Key=_dump({"PK": f"FLAG#{key}", "SK": f"ENV#{env}"}),
            ConsistentRead=True,
        )
        return _environment(_load(result["Item"])) if "Item" in result else None

    @_translate_outages
    def get_environments(self, env: str, keys: list[str]) -> dict[str, dict]:
        """State of up to 100 distinct flags in one environment. Unknown flags are left out."""
        found = {}
        pending = {self.table: {
            "Keys": [_dump({"PK": f"FLAG#{key}", "SK": f"ENV#{env}"}) for key in keys],
            "ConsistentRead": True,
        }}
        for attempt in range(ATTEMPTS):
            if attempt:
                backoff(attempt)
            result = self.client.batch_get_item(RequestItems=pending)
            for item in map(_load, result["Responses"].get(self.table, [])):
                found[item["flag_key"]] = _environment(item)
            pending = result.get("UnprocessedKeys")
            if not pending:
                return found
        raise StorageUnavailable()

    @_translate_outages
    def update_environment(self, key: str, env: str, expected_version: int,
                           status: str | None, tenants: list[str] | None,
                           regions: list[str] | None = None, actor: str = "system") -> dict:
        """Change one state item. None keeps the stored status, tenants or regions."""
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
        self._versioned_update(current, "environment", expression, names, values, audit)
        return _environment(updated)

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
                          names: dict, values: dict, audit: dict) -> None:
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
            failed = self._transact([{"Update": update}, audit])
        except StorageUnavailable:
            failed = []
            # Competing writers can use up the retries; report that as the conflict it is.
            stored = self.client.get_item(TableName=self.table, Key=key, ConsistentRead=True)
            if "Item" in stored and _load(stored["Item"])["version"] == current["version"]:
                raise
        else:
            if not failed:
                return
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
