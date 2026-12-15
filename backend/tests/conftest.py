import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateSchema, DropSchema

from hms.api.app import create_app
from hms.config import Settings
from hms.infrastructure.database import build_engine, migrate
from hms.infrastructure.seed import seed_demo
from tests.http import ORIGIN, PASSWORD, SECRET


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    levels = {"unit", "integration", "contract", "e2e"}
    for item in items:
        level = item.path.parent.name
        if level in levels:
            item.add_marker(level)


@pytest.fixture
def postgres_engine() -> Iterator[Engine]:
    url = os.environ.get("HMS_TEST_DATABASE_URL")
    if not url and os.environ.get("HMS_REQUIRE_TEST_DATABASE") == "1":
        pytest.fail("HMS_TEST_DATABASE_URL is required for this run")
    if not url:
        pytest.skip("HMS_TEST_DATABASE_URL is not configured")
    schema = f"test_{uuid4().hex}"
    admin = build_engine(url)
    with admin.begin() as conn:
        conn.execute(CreateSchema(schema))
    engine = build_engine(url)

    @event.listens_for(engine, "connect")
    def set_search_path(conn, _) -> None:  # type: ignore[no-untyped-def]
        with conn.cursor() as cursor:
            cursor.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        conn.commit()

    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def migrated_postgres(postgres_engine: Engine) -> Engine:
    migrate(postgres_engine)
    return postgres_engine


@pytest.fixture
def config() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=SecretStr("postgresql://test@localhost/test"),
        signing_secret=SecretStr(SECRET),
        app_env="test",
        public_origin=ORIGIN["Origin"],
        demo_enabled=True,
    )


@pytest.fixture
def client(migrated_postgres: Engine, config: Settings) -> Iterator[TestClient]:
    seed_demo(migrated_postgres, PASSWORD)
    with TestClient(create_app(config, database_engine=migrated_postgres)) as client:
        yield client
