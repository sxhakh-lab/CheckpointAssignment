import os
import uuid

import pytest

from app import create_app
from app.bootstrap import bootstrap
from app.config import Config
from app.dal.repository import Repository

APP_URL = "http://localhost:8080"


def sign_in(app, *roles):
    """A browser session for a user with these roles."""
    client = app.test_client()
    client.environ_base["HTTP_ORIGIN"] = APP_URL
    with client.session_transaction(base_url=APP_URL) as session:
        session["user"] = {"username": "test-user", "name": "Test User", "roles": list(roles)}
    return client


@pytest.fixture
def config():
    """A seeded table of its own for every test."""
    config = Config(
        table_name=f"test_{uuid.uuid4().hex}",
        dynamodb_endpoint=os.environ["DYNAMODB_ENDPOINT"],
        create_table=True,
        seed_data=True,
        eval_cache_ttl_seconds=0,  # changes are visible at once; test_cache.py covers the cache
        app_url=APP_URL,
        session_secret="test",
        session_cookie_secure=False,
    )
    bootstrap(config)
    yield config
    Repository(config).client.delete_table(TableName=config.table_name)


@pytest.fixture
def repository(config):
    return Repository(config)


@pytest.fixture
def app(config, tmp_path):
    (tmp_path / "index.html").write_text("<title>ui</title>")
    return create_app(config, static_dir=tmp_path)


@pytest.fixture
def client(app):
    """May do everything. test_auth.py covers what each role may do."""
    return sign_in(app, "manager", "developer")
