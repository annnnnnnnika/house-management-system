from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from hms.application.ports import Work
from hms.domain.errors import Conflict, DomainError, InvalidInput
from hms.infrastructure.store import PgStore


class StorageUnavailable(DomainError):
    """The operation can be retried after storage recovers."""


def build_engine(url: str) -> Engine:
    return create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        pool_size=5,
        max_overflow=5,
        pool_timeout=3,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 2,
            "options": "-c statement_timeout=5000 -c lock_timeout=3000 -c timezone=UTC",
        },
    )


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    return config


def migrate(engine: Engine, revision: str = "head", *, downgrade: bool = False) -> None:
    config = migration_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        action = command.downgrade if downgrade else command.upgrade
        action(config, revision)


def expected_revisions() -> set[str]:
    return set(ScriptDirectory.from_config(migration_config()).get_heads())


def schema_ready(engine: Engine, revisions: set[str]) -> bool:
    try:
        with engine.connect() as connection:
            current = set(
                connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
            )
    except SQLAlchemyError:
        return False
    return current == revisions


class PgUnitOfWork:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @contextmanager
    def transaction(self, *, snapshot: bool = False) -> Iterator[Work]:
        try:
            with self.engine.begin() as connection:
                if snapshot:
                    connection.exec_driver_sql(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                    )
                yield PgStore(connection)
        except PoolTimeout:
            raise StorageUnavailable("database_unavailable") from None
        except DBAPIError as error:
            state = getattr(error.orig, "sqlstate", None)
            if state == "23505":
                raise Conflict("database_conflict") from None
            if state in {"23502", "23503", "23514", "22001", "22003"}:
                raise InvalidInput("database_constraint") from None
            if state in {"40001", "40P01", "55P03", "57014"} or error.connection_invalidated:
                raise StorageUnavailable("database_unavailable") from None
            if state is None or str(state).startswith("08"):
                raise StorageUnavailable("database_unavailable") from None
            raise StorageUnavailable("database_error") from None


class BoundUnitOfWork:
    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    @contextmanager
    def transaction(self, *, snapshot: bool = False) -> Iterator[Work]:
        if snapshot:
            raise RuntimeError("Snapshot requires an independent transaction")
        with self.connection.begin_nested():
            yield PgStore(self.connection)
