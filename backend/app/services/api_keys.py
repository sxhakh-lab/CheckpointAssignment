"""API keys for applications. Each key works for one application and one environment."""
import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable

from ..dal.entities import ApiKey
from ..dal.repository import Repository
from ..errors import StorageUnavailable, Unauthenticated

log = logging.getLogger(__name__)

CACHE_SECONDS = 60  # so revoking a key takes up to a minute
STALE_SECONDS = 300  # like evaluation, keep working through a short storage outage

_TOKEN = re.compile(r"ffs_([0-9a-f]{16})_([A-Za-z0-9_-]{43})")


def _hash(secret: str) -> str:
    # A fast hash is enough: the secret is long and random, so it can't be guessed.
    return hashlib.sha256(secret.encode()).hexdigest()


def create_key(repository: Repository, app: str, env: str) -> tuple[str, str]:
    """Return (key ID, full key). The full key can't be recovered later."""
    key_id, secret = secrets.token_hex(8), secrets.token_urlsafe(32)
    repository.put_api_key(key_id, _hash(secret), app, env)
    return key_id, f"ffs_{key_id}_{secret}"


class ApiKeyService:
    def __init__(self, repository: Repository, clock: Callable[[], float] = time.monotonic):
        self.repository = repository
        self.clock = clock
        self._cache: dict[str, tuple[ApiKey, float]] = {}  # only keys that exist, so it stays small
        self._lock = threading.Lock()

    def authenticate(self, header: str) -> ApiKey:
        """Return the key's record for an Authorization header, or raise Unauthenticated."""
        scheme, _, token = header.partition(" ")
        match = _TOKEN.fullmatch(token.strip())
        if scheme.lower() == "bearer" and match:
            record = self._find(match[1])
            if record and not record.revoked_at and hmac.compare_digest(record.hash, _hash(match[2])):
                return record
        raise Unauthenticated("The API key is invalid or was revoked.")

    def _find(self, key_id: str) -> ApiKey | None:
        now = self.clock()
        with self._lock:
            record, read_at = self._cache.get(key_id, (None, None))
        if record and now - read_at < CACHE_SECONDS:
            return record
        try:
            fresh = self.repository.get_api_key(key_id)
        except StorageUnavailable:
            if record and now - read_at < STALE_SECONDS:
                log.warning("storage unavailable, using cached API key %s", key_id)
                return record
            raise
        if fresh:
            with self._lock:
                self._cache[key_id] = (fresh, now)
        return fresh
