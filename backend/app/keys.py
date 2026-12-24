"""Manage API keys. Run with: python -m app.keys create --app billing --env prod"""
import argparse
import sys

from .catalog import Catalog
from .config import Config
from .errors import StorageUnavailable
from .dal.repository import Repository
from .services.api_keys import create_key
from .validation import is_name


def _app_name(value: str) -> str:
    if not is_name(value):
        raise argparse.ArgumentTypeError("use lowercase letters and digits, separated by single hyphens")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.keys")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a key and print it once")
    create.add_argument("--app", required=True, type=_app_name, help="application that will use the key")
    create.add_argument("--env", required=True, help="dev, staging, prod or an added environment")
    revoke = commands.add_parser("revoke", help="disable a key; takes up to a minute")
    revoke.add_argument("id", help="the key ID that was printed by create")
    args = parser.parse_args(argv)

    repository = Repository(Config.from_env())
    try:
        if args.command == "create":
            if not Catalog(repository).has_environment(args.env):
                parser.error(f"there is no environment called {args.env!r}")
            key_id, key = create_key(repository, args.app, args.env)
            print(f"ID:  {key_id}\nKey: {key}\nStore the key now. It can't be shown again.")
        elif repository.revoke_api_key(args.id):
            print(f"Revoked {args.id}.")
        else:
            print(f"There is no key with ID {args.id}.", file=sys.stderr)
            return 1
    except StorageUnavailable:
        print("Storage is unavailable.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
