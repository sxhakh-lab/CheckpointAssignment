"""The environments and regions that exist: the built-in ones, and those a manager added."""
import logging
import time
from collections.abc import Callable

from .errors import (
    AlreadyExists,
    EnvironmentNotFound,
    RegionNotFound,
    StorageUnavailable,
    ValidationError,
)
from .repository import Repository
from .validation import ENVIRONMENTS, MAX_ENVIRONMENTS, MAX_REGIONS, REGIONS

log = logging.getLogger(__name__)

STALE_SECONDS = 300


class Catalog:
    """`cached=True` is for evaluation: up to `ttl` seconds old, and it survives a short outage."""

    def __init__(self, repository: Repository, ttl: float = 0,
                 clock: Callable[[], float] = time.monotonic):
        self.repository = repository
        self.ttl = ttl
        self.clock = clock
        self._last: tuple[dict[str, list[str]], float] | None = None
        self._retry_at = 0.0

    def environments(self, cached: bool = False) -> tuple[str, ...]:
        """Built-in ones first, then the others in the order they were added."""
        settings = self._settings(cached)
        removed = settings.get("removed", [])
        return (*(env for env in ENVIRONMENTS if env not in removed), *settings["environment"])

    def regions(self, cached: bool = False) -> tuple[str, ...]:
        settings = self._settings(cached)
        removed = settings.get("removed-region", [])
        return tuple(sorted({*(region for region in REGIONS if region not in removed), *settings["region"]}))

    def has_environment(self, name, cached: bool = False) -> bool:
        return name in self.environments(cached)

    def has_region(self, name, cached: bool = False) -> bool:
        return name in self.regions(cached)

    def add(self, kind: str, name: str, actor: str) -> None:
        """Add an "environment" or a "region"."""
        existing, limit = ((self.environments(), MAX_ENVIRONMENTS) if kind == "environment"
                           else (self.regions(), MAX_REGIONS))
        if name in existing:
            raise AlreadyExists(kind)
        # Two additions at the same moment could pass the limit by one, which is harmless.
        if len(existing) >= limit:
            raise ValidationError({"name": f"There can be at most {limit} {kind}s."})
        self._purge(kind, name, actor)  # in case deleting it was interrupted
        if not self.repository.add_setting(kind, name, actor):
            raise AlreadyExists(kind)
        self._last = None

    def delete(self, kind: str, name: str, actor: str) -> None:
        """Delete an "environment" or a "region", and everything flags stored about it."""
        existing = self.environments() if kind == "environment" else self.regions()
        if not (name in existing and self.repository.remove_setting(kind, name, actor)):
            raise EnvironmentNotFound() if kind == "environment" else RegionNotFound()
        self._last = None
        self._purge(kind, name, actor)

    def _purge(self, kind: str, name: str, actor: str) -> None:
        if kind == "environment":
            self.repository.purge_environment(name, actor)
        else:
            self.repository.purge_region(name, actor)

    def _settings(self, cached: bool) -> dict[str, list[str]]:
        now = self.clock()
        last = self._last
        if cached and last and (now - last[1] < self.ttl or now < self._retry_at):
            return last[0]
        try:
            settings = self.repository.list_settings()
        except StorageUnavailable:
            if cached and last and now - last[1] < STALE_SECONDS:
                log.warning("storage unavailable, using the last known environments and regions")
                self._retry_at = now + self.ttl  # don't make every request wait for another timeout
                return last[0]
            raise
        self._last = (settings, now)
        return settings
