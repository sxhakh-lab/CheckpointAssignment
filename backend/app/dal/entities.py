"""What the repository returns. Each entity parses itself from stored items.

Entities know the attribute names of the table, but not how to read it. Fields are in the
order the API returns them.
"""
from collections.abc import Iterable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class EnvironmentState:
    """A flag's state in one environment.

    The defaults are the state of an environment that has no item yet, because it was added
    after the flag and the flag was never changed there.
    """
    status: str = "OFF"
    tenants: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()
    tenant_count: int = 0
    version: int = 1
    updated_at: str | None = None
    updated_by: str | None = None

    @classmethod
    def from_item(cls, item: dict) -> "EnvironmentState":
        return cls(
            status=item["status"],
            tenants=tuple(sorted(item.get("tenants", ()))),  # DynamoDB can't store an empty set
            regions=tuple(sorted(item.get("regions", ()))),
            tenant_count=int(item["tenant_count"]),
            version=int(item["version"]),
            updated_at=item["updated_at"],
            updated_by=item.get("updated_by"),  # missing on items from before sign-in existed
        )


@dataclass(frozen=True)
class EnvironmentSummary:
    """The part of an environment's state that is in the index. The defaults are as above."""
    status: str = "OFF"
    tenant_count: int = 0
    version: int = 1

    @classmethod
    def from_item(cls, item: dict) -> "EnvironmentSummary":
        return cls(status=item["status"], tenant_count=int(item["tenant_count"]),
                   version=int(item["version"]))


@dataclass(frozen=True)
class Flag:
    key: str
    name: str
    description: str
    owner: str
    created_at: str
    updated_at: str
    updated_by: str | None
    version: int
    environments: dict[str, EnvironmentState]  # only those that have an item

    @classmethod
    def from_items(cls, items: Iterable[dict]) -> "Flag | None":
        """From all items of one flag. None if its metadata is missing, so it doesn't exist."""
        meta, environments = None, {}
        for item in items:
            if item["SK"] == "META":
                meta = item
            else:
                environments[item["env"]] = EnvironmentState.from_item(item)
        if meta is None:
            return None
        return cls(
            key=meta["flag_key"], name=meta["name"], description=meta["description"],
            owner=meta["owner"], created_at=meta["created_at"], updated_at=meta["updated_at"],
            updated_by=meta.get("updated_by"), version=int(meta["version"]),
            environments=environments,
        )


@dataclass(frozen=True)
class FlagSummary:
    """A flag as shown in the list."""
    key: str
    name: str
    owner: str
    version: int
    environments: dict[str, EnvironmentSummary]  # only those that have an item

    @classmethod
    def list_from_items(cls, items: Iterable[dict]) -> "list[FlagSummary]":
        """From the index items of all flags, sorted by key."""
        metas, environments = {}, {}
        for item in items:
            if item["entity"] == "FLAG":
                metas[item["flag_key"]] = item
            else:
                environments.setdefault(item["flag_key"], {})[item["env"]] = EnvironmentSummary.from_item(item)
        return [
            cls(key=key, name=meta["name"], owner=meta["owner"], version=int(meta["version"]),
                environments=environments.get(key, {}))
            for key, meta in sorted(metas.items())
        ]


@dataclass(frozen=True)
class AuditEntry:
    id: str
    timestamp: str
    actor: str
    action: str
    env: str | None
    before: dict | None
    after: dict | None
    tenants_added: list[str]
    tenants_removed: list[str]

    @classmethod
    def from_item(cls, item: dict) -> "AuditEntry":
        return cls(
            id=item["SK"], timestamp=item["timestamp"], actor=item["actor"], action=item["action"],
            env=item.get("env"), before=item.get("before"), after=item.get("after"),
            tenants_added=item.get("tenants_added", []),
            tenants_removed=item.get("tenants_removed", []),
        )


@dataclass(frozen=True)
class ApiKey:
    id: str
    hash: str = field(repr=False)  # keeps it out of logs
    app: str
    env: str
    revoked_at: str | None = None

    @classmethod
    def from_item(cls, item: dict) -> "ApiKey":
        return cls(id=item["PK"].removeprefix("APIKEY#"), hash=item["hash"], app=item["app"],
                   env=item["env"], revoked_at=item.get("revoked_at"))


@dataclass(frozen=True)
class Settings:
    """Added names in the order they were added, and the built-in ones that were removed."""
    environments: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()
    removed_environments: tuple[str, ...] = ()
    removed_regions: tuple[str, ...] = ()

    @classmethod
    def from_items(cls, items: Iterable[dict]) -> "Settings":
        ordered = sorted(items, key=lambda item: (item["created_at"], item["name"]))

        def names(kind: str) -> tuple[str, ...]:
            return tuple(item["name"] for item in ordered if item["kind"] == kind)

        return cls(environments=names("environment"), regions=names("region"),
                   removed_environments=names("removed"), removed_regions=names("removed-region"))
