import os
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_CACHE_TTL_SECONDS = 10  # a change must take effect within 10 seconds
MIN_SECRET_LENGTH = 32


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false")


def _cache_ttl() -> float:
    name = "EVAL_CACHE_TTL_SECONDS"
    problem = f"{name} must be a number from 0 to {MAX_CACHE_TTL_SECONDS}"
    try:
        value = float(os.environ.get(name, "5"))
    except ValueError:
        raise ValueError(problem) from None
    if not 0 <= value <= MAX_CACHE_TTL_SECONDS:  # also false for nan
        raise ValueError(problem)
    return value


def _session_secret(app_url: str) -> str | None:
    """The secret must be long, except when the service is only used on this machine."""
    secret = os.environ.get("SESSION_SECRET") or None
    local = urlsplit(app_url).hostname in ("localhost", "127.0.0.1", "::1")
    if secret and len(secret) < MIN_SECRET_LENGTH and not local:
        raise ValueError(f"SESSION_SECRET must have at least {MIN_SECRET_LENGTH} characters")
    return secret


@dataclass(frozen=True)
class Config:
    table_name: str = "feature_flags"
    dynamodb_endpoint: str | None = None  # None means real AWS
    aws_region: str = "us-east-1"
    create_table: bool = False
    seed_data: bool = False
    log_level: str = "INFO"
    eval_cache_ttl_seconds: float = 5  # 0 disables the cache
    app_url: str = "http://localhost:8080"  # as seen by the browser, without a trailing slash
    session_secret: str | None = None  # required to start the app
    session_cookie_secure: bool = True
    oidc_metadata_url: str | None = None  # where the app reaches the provider
    oidc_issuer: str | None = None  # the name the provider must identify itself by
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None

    @classmethod
    def from_env(cls) -> "Config":
        """Raise ValueError if a setting is invalid, so that the service doesn't start with it."""
        app_url = os.environ.get("APP_URL", "http://localhost:8080").rstrip("/")
        return cls(
            table_name=os.environ.get("TABLE_NAME", "feature_flags"),
            dynamodb_endpoint=os.environ.get("DYNAMODB_ENDPOINT") or None,
            aws_region=os.environ.get("AWS_REGION", "us-east-1"),
            create_table=_bool("CREATE_TABLE", False),
            seed_data=_bool("SEED_DATA", False),
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            eval_cache_ttl_seconds=_cache_ttl(),
            app_url=app_url,
            session_secret=_session_secret(app_url),
            session_cookie_secure=_bool("SESSION_COOKIE_SECURE", True),
            oidc_metadata_url=os.environ.get("OIDC_METADATA_URL") or None,
            oidc_issuer=os.environ.get("OIDC_ISSUER") or None,
            oidc_client_id=os.environ.get("OIDC_CLIENT_ID") or None,
            oidc_client_secret=os.environ.get("OIDC_CLIENT_SECRET") or None,
        )
