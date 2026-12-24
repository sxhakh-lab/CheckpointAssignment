import logging
from collections.abc import Callable

from ..catalog import Catalog
from ..errors import EnvironmentNotFound, FlagNotFound, ValidationError, VersionConflict
from ..permissions import User
from ..repository import ATTEMPTS, Repository, backoff
from ..validation import (
    check_tenant_count,
    clean_tenant_id,
    encode_cursor,
    is_flag_key,
    parse_added_tenants,
    parse_history,
    parse_listing,
    parse_metadata_change,
    parse_new_flag,
    parse_state_change,
)

log = logging.getLogger(__name__)

# A flag has no item for an environment added after it, until it is first changed there.
_MISSING_SUMMARY = {"status": "OFF", "tenant_count": 0, "version": 1}
_MISSING_DETAILS = {"status": "OFF", "tenants": [], "regions": [], "tenant_count": 0, "version": 1,
                    "updated_at": None, "updated_by": None}


def _complete(environments: dict[str, dict], missing: dict, names: tuple[str, ...]) -> dict[str, dict]:
    """The existing environments in display order, with those without an item shown as OFF."""
    return {env: environments.get(env, missing) for env in names}


def _check_path(key: str) -> None:
    if not is_flag_key(key):
        raise FlagNotFound()


class FlagService:
    def __init__(self, repository: Repository, catalog: Catalog):
        self.repository = repository
        self.catalog = catalog

    def _check_environment_path(self, key: str, env: str) -> None:
        if not self.catalog.has_environment(env):
            raise EnvironmentNotFound()
        _check_path(key)

    def list_flags(self, args) -> dict:
        search, limit, after = parse_listing(args)
        matches = [
            flag for flag in self.repository.list_flags()
            if search in flag[0]["key"].lower() and (after is None or flag[0]["key"] > after)
        ]
        names = self.catalog.environments()
        items = [
            {**meta, "environments": _complete(environments, _MISSING_SUMMARY, names)}
            for meta, environments in matches[:limit]
        ]
        more = len(matches) > limit
        return {"items": items, "next_cursor": encode_cursor(items[-1]["key"]) if more else None}

    def create_flag(self, user: User, body) -> dict:
        user.check_can_edit_flags()
        flag = parse_new_flag(body)
        self.repository.create_flag(**flag, actor=user.username, env_names=self.catalog.environments())
        return self.get_flag(flag["key"])

    def edit_flag(self, user: User, key: str, body) -> dict:
        user.check_can_edit_flags()
        _check_path(key)
        version, changes = parse_metadata_change(body)
        self.repository.update_metadata(key, version, changes, user.username)
        return self.get_flag(key)

    def delete_flag(self, user: User, key: str) -> None:
        user.check_can_edit_flags()
        _check_path(key)
        self.repository.delete_flag(key, user.username)

    def get_flag(self, key: str) -> dict:
        flag = self.repository.get_flag(key) if is_flag_key(key) else None
        if flag is None:
            raise FlagNotFound()
        meta, environments = flag
        return {**meta, "environments": _complete(environments, _MISSING_DETAILS, self.catalog.environments())}

    def get_history(self, key: str, args) -> dict:
        """Audit entries, newest first. They remain after the flag is deleted."""
        _check_path(key)
        limit, after = parse_history(args)
        entries = self.repository.list_audit(key, limit + 1, after)
        items = [
            {
                "id": entry["SK"], "timestamp": entry["timestamp"], "actor": entry["actor"],
                "action": entry["action"], "env": entry.get("env"),
                "before": entry.get("before"), "after": entry.get("after"),
                "tenants_added": entry.get("tenants_added", []),
                "tenants_removed": entry.get("tenants_removed", []),
            }
            for entry in entries[:limit]
        ]
        more = len(entries) > limit
        return {"items": items, "next_cursor": encode_cursor(items[-1]["id"]) if more else None}

    def change_state(self, user: User, key: str, env: str, body) -> dict:
        self._check_environment_path(key, env)
        user.check_can_change()
        version, status, tenants, regions = parse_state_change(body, self.catalog)
        resulting_status = status
        if status is None:
            current = self.repository.get_environment(key, env)
            if current is None:
                raise FlagNotFound()
            if current["version"] != version:
                raise VersionConflict(current["version"])
            # The update below requires the same version, so this status can't change before it.
            resulting_status = current["status"]
        user.check_can_set(env, resulting_status)
        updated = self.repository.update_environment(
            key, env, version, status, tenants, regions, user.username)
        return {"environment": env, **updated}

    def add_tenants(self, user: User, key: str, env: str, body) -> dict:
        self._check_environment_path(key, env)
        user.check_can_change()
        added = parse_added_tenants(body)
        return self._change_tenants(user, key, env, lambda tenants: tenants | set(added))

    def remove_tenant(self, user: User, key: str, env: str, tenant_id: str) -> dict:
        self._check_environment_path(key, env)
        user.check_can_change()
        removed = clean_tenant_id(tenant_id)
        if removed is None:
            raise ValidationError({"tenant_id": "Must be a valid tenant ID."})
        return self._change_tenants(user, key, env, lambda tenants: tenants - {removed})

    def _change_tenants(self, user: User, key: str, env: str,
                        change: Callable[[set[str]], set[str]]) -> dict:
        """Read, modify and write the list, starting over if someone else changed it."""
        for attempt in range(ATTEMPTS):
            current = self.repository.get_environment(key, env)
            if current is None:
                raise FlagNotFound()
            user.check_can_set(env, current["status"])
            before = set(current["tenants"])
            after = change(before)
            if after == before:
                return {"environment": env, **current}
            check_tenant_count(len(after))
            try:
                updated = self.repository.update_environment(
                    key, env, current["version"], None, sorted(after), actor=user.username)
                return {"environment": env, **updated}
            except VersionConflict:
                if attempt == ATTEMPTS - 1:
                    raise
                backoff(attempt)
