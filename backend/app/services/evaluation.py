from collections.abc import Collection

from ..errors import FlagNotFound
from ..evaluation_cache import EvaluationCache


def evaluate(status: str, tenants: Collection[str], tenant_id: str,
             regions: Collection[str] = (), region: str | None = None) -> tuple[bool, str]:
    """Decide whether a flag is enabled for a tenant, optionally in a region. Returns (enabled, reason)."""
    if status == "ON":
        return True, "ON_FOR_EVERYONE"
    if status == "TARGETED":
        if tenant_id in tenants:
            return True, "TENANT_TARGETED"
        if region is not None and region in regions:
            return True, "REGION_TARGETED"
        return False, "TENANT_NOT_TARGETED"
    return False, "OFF"


class EvaluationService:
    def __init__(self, cache: EvaluationCache):
        self.cache = cache

    def evaluate_flag(self, flag_key: str, environment: str, tenant_id: str,
                      region: str | None = None) -> dict:
        state = self.cache.get_many(environment, [flag_key])[flag_key]
        if state is None:
            raise FlagNotFound()
        enabled, reason = evaluate(state.status, state.tenants, tenant_id, state.regions, region)
        sent = {"flag_key": flag_key, "environment": environment, "tenant_id": tenant_id}
        if region is not None:
            sent["region"] = region
        return {**sent, "enabled": enabled, "reason": reason}

    def evaluate_flags(self, environment: str, tenant_id: str, flag_keys: list[str],
                       region: str | None = None) -> dict:
        states = self.cache.get_many(environment, flag_keys)
        return {
            "results": {key: evaluate(state.status, state.tenants, tenant_id, state.regions, region)[0]
                        for key, state in states.items() if state},
            "not_found": [key for key in flag_keys if states[key] is None],
        }
