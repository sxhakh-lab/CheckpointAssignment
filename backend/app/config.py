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
        )
