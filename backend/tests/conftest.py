import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from psycopg import sql
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateSchema, DropSchema

from hms.infrastructure.database import build_engine, migrate


@pytest.fixture
def postgres_engine() -> Iterator[Engine]:
    url = os.environ.get("HMS_TEST_DATABASE_URL")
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
