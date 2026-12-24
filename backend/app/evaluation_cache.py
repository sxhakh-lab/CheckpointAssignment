"""Per-process cache of environment states, used only by the evaluation API."""
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from .errors import StorageUnavailable
from .repository import Repository

log = logging.getLogger(__name__)

STALE_SECONDS = 300
REFRESH_SECONDS = 1  # how long other threads may use an entry that one thread is refreshing
MAX_ENTRIES = 10_000  # unknown keys are cached too, so the size needs a bound


@dataclass(frozen=True)
class State:
    status: str
    tenants: frozenset[str]
    regions: frozenset[str]


@dataclass
class _Entry:
    state: State | None  # None means the flag doesn't exist
    read_at: float
    refresh_at: float


class EvaluationCache:
    def __init__(self, repository: Repository, ttl: float,
                 clock: Callable[[], float] = time.monotonic, max_entries: int = MAX_ENTRIES):
        self.repository = repository
        self.ttl = ttl
        self.clock = clock
        self.max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str], _Entry] = OrderedDict()
        self._lock = threading.Lock()  # never held while reading from DynamoDB

    def get_many(self, env: str, keys: list[str]) -> dict[str, State | None]:
        """State of each distinct key, or None for flags that don't exist."""
        now = self.clock()
        with self._lock:
            states = {}
            for key in keys:
                entry = self._entries.get((env, key))
                if entry is None:
                    continue
                if now < entry.refresh_at:
                    states[key] = entry.state
                else:
                    # This thread refreshes; the others don't all repeat the read.
                    # Never extends the age of an entry beyond the TTL plus REFRESH_SECONDS.
                    entry.refresh_at = max(entry.refresh_at, entry.read_at + self.ttl + REFRESH_SECONDS)
        missing = [key for key in keys if key not in states]
        if missing:
            try:
                states.update(self._read(env, missing, now))
            except StorageUnavailable:
                last_known = self._last_known(env, missing)
                if last_known is None:
                    raise
                states.update(last_known)
        return states

    def _read(self, env: str, keys: list[str], started: float) -> dict[str, State | None]:
        if len(keys) == 1:
            item = self.repository.get_environment(keys[0], env)
            items = {keys[0]: item} if item else {}
        else:
            items = self.repository.get_environments(env, keys)
        states = {
            key: State(items[key]["status"], frozenset(items[key]["tenants"]), frozenset(items[key]["regions"]))
            if key in items else None
            for key in keys
        }
        if self.ttl > 0:
            with self._lock:
                for key, state in states.items():
                    current = self._entries.get((env, key))
                    # A slow read must not replace the result of one that started later.
                    if current is None or current.read_at <= started:
                        self._entries[env, key] = _Entry(state, started, started + self.ttl)
                        self._entries.move_to_end((env, key))
                while len(self._entries) > self.max_entries:
                    self._entries.popitem(last=False)
        return states

    def _last_known(self, env: str, keys: list[str]) -> dict[str, State | None] | None:
        """Expired entries for all keys, or None if any key has no usable entry."""
        now = self.clock()
        states = {}
        with self._lock:
            for key in keys:
                entry = self._entries.get((env, key))
                if entry is None or now - entry.read_at > STALE_SECONDS:
                    return None
                # Don't make every request wait for another timeout.
                entry.refresh_at = max(entry.refresh_at, now + self.ttl)
                states[key] = entry.state
        log.warning("storage unavailable, serving last known state of %d flag(s) in %s", len(keys), env)
        return states
