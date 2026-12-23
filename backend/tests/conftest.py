import os
import uuid

import pytest

from app import create_app
from app.bootstrap import bootstrap
from app.config import Config
from app.repository import Repository


@pytest.fixture
def config():
    """A seeded table of its own for every test."""
    config = Config(
        table_name=f"test_{uuid.uuid4().hex}",
        dynamodb_endpoint=os.environ["DYNAMODB_ENDPOINT"],
        create_table=True,
        seed_data=True,
        eval_cache_ttl_seconds=0,  # changes are visible at once; test_cache.py covers the cache
    )
    bootstrap(config)
    yield config
    Repository(config).client.delete_table(TableName=config.table_name)


@pytest.fixture
def repository(config):
    return Repository(config)


@pytest.fixture
def client(config, tmp_path):
    (tmp_path / "index.html").write_text("<title>ui</title>")
    return create_app(config, static_dir=tmp_path).test_client()
