"""Create the table and seed it once. Run with: python -m app.bootstrap"""
import logging
import sys
import time

from .config import Config
from .errors import FlagAlreadyExists, StorageUnavailable
from .logs import configure_logging
from .dal.repository import Repository

log = logging.getLogger("app.bootstrap")

RETRY_SECONDS = 30

SEED_FLAGS = [
    {
        "key": "new-checkout", "name": "New checkout", "owner": "payments",
        "description": "Redesigned checkout flow",
        "environments": {"dev": ("ON", []), "staging": ("TARGETED", ["acme", "globex"]), "prod": ("OFF", [])},
    },
    {
        "key": "dark-mode", "name": "Dark mode", "owner": "web",
        "description": "Dark color theme",
        "environments": {"dev": ("ON", []), "staging": ("ON", []), "prod": ("ON", [])},
    },
    {
        "key": "beta-reports", "name": "Beta reports", "owner": "analytics",
        "description": "New reporting screens",
        "environments": {"dev": ("TARGETED", ["acme"]), "staging": ("OFF", []), "prod": ("OFF", [])},
    },
]


def seed(repository: Repository) -> None:
    if repository.is_seeded():
        log.info("already seeded")
        return
    for flag in SEED_FLAGS:
        try:
            repository.create_flag(**flag)
        except FlagAlreadyExists:
            log.info("flag %s already exists, not overwriting", flag["key"])
    # Written last, so an interrupted seed is finished on the next start.
    repository.mark_seeded()
    log.info("seeded %d flags", len(SEED_FLAGS))


def bootstrap(config: Config, retry_seconds: float = RETRY_SECONDS) -> None:
    repository = Repository(config)
    deadline = time.monotonic() + retry_seconds
    while True:
        try:
            if config.create_table:
                created = repository.create_table()
                log.info("table %s %s", config.table_name, "created" if created else "already exists")
            if config.seed_data:
                seed(repository)
            return
        except StorageUnavailable:
            if time.monotonic() >= deadline:
                raise
            log.warning("DynamoDB is not ready, retrying")
            time.sleep(1)


def main() -> None:
    config = Config.from_env()
    configure_logging(config.log_level)
    try:
        bootstrap(config)
    except StorageUnavailable:
        log.error("DynamoDB at %s was not reachable within %d seconds",
                  config.dynamodb_endpoint or "AWS", RETRY_SECONDS)
        sys.exit(1)


if __name__ == "__main__":
    main()
