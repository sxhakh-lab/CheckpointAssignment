import os
from dataclasses import dataclass


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes")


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
        return cls(
            table_name=os.environ.get("TABLE_NAME", "feature_flags"),
            dynamodb_endpoint=os.environ.get("DYNAMODB_ENDPOINT") or None,
            aws_region=os.environ.get("AWS_REGION", "us-east-1"),
            create_table=_bool("CREATE_TABLE", False),
            seed_data=_bool("SEED_DATA", False),
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            eval_cache_ttl_seconds=float(os.environ.get("EVAL_CACHE_TTL_SECONDS", "5")),
            app_url=os.environ.get("APP_URL", "http://localhost:8080").rstrip("/"),
            session_secret=os.environ.get("SESSION_SECRET") or None,
            session_cookie_secure=_bool("SESSION_COOKIE_SECURE", True),
            oidc_metadata_url=os.environ.get("OIDC_METADATA_URL") or None,
            oidc_issuer=os.environ.get("OIDC_ISSUER") or None,
            oidc_client_id=os.environ.get("OIDC_CLIENT_ID") or None,
            oidc_client_secret=os.environ.get("OIDC_CLIENT_SECRET") or None,
        )
