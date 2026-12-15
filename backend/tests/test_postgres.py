from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from hms.api.dependencies import compose_services
from hms.application.ports import Actor
from hms.domain.access import User
from hms.domain.billing import PaymentOutcome
from hms.domain.errors import Conflict
from hms.domain.publications import Expense
from hms.domain.values import Money, Period
from hms.infrastructure.credentials import ArgonPasswords
from hms.infrastructure.database import PgUnitOfWork, expected_revisions, migrate, schema_ready
from hms.infrastructure.seed import DEMO, seed_demo

PASSWORD = "disposable-postgres-test"


def test_migration_upgrade_and_downgrade_are_repeatable(postgres_engine: Engine) -> None:
    revisions = expected_revisions()
    for _ in range(3):
        migrate(postgres_engine)
        assert schema_ready(postgres_engine, revisions)
        migrate(postgres_engine, "base", downgrade=True)
        assert not schema_ready(postgres_engine, revisions)
    migrate(postgres_engine)
    assert schema_ready(postgres_engine, revisions)


def test_seed_preserves_existing_data_and_round_trips(migrated_postgres: Engine) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    services = compose_services(PgUnitOfWork(engine), ArgonPasswords(), demo_enabled=True)
    billing = services.billing
    resident = Actor(DEMO.resident)
    representative = Actor(DEMO.representative)
    charges = billing.list_charges(resident, DEMO.account)
    assert [c.total_minor for c in charges] == [160050, 135050]
    created = billing.start_payment(resident, DEMO.charge, "seed-check")
    billing.simulate(resident, created.id, PaymentOutcome.SUCCEEDED)

    seed_demo(engine, PASSWORD)
    engine.dispose()

    assert len(billing.history(resident, DEMO.account)) == 2
    assert billing.charge_detail(resident, DEMO.charge).balance_minor == 0
    report = services.publications.list_reports(resident, DEMO.house, Period(2025, 2))[0]
    draft = services.publications.create_revision(representative, report.id, "Сверка расходов")
    expense = Expense(uuid4(), "Ремонт", "Замена освещения", Money(30000))
    revised = services.publications.revise_report(
        representative, draft.id, (expense,), draft.version
    )
    active = services.publications.publish_report(representative, revised.id, "activate")
    assert services.publications.list_reports(resident, DEMO.house, Period(2025, 2)) == (active,)
    invite = services.access.issue_invitation(representative, DEMO.account, "new@hms.example")
    user_id = services.access.register("new@hms.example", PASSWORD)
    link = services.access.redeem_invitation(Actor(user_id), invite.code)
    assert link.account_id == DEMO.account


def test_parallel_payments_serialize_across_postgres_connections(migrated_postgres: Engine) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    billing = compose_services(PgUnitOfWork(engine), ArgonPasswords(), demo_enabled=True).billing
    together = Barrier(2, timeout=5)

    def pay(user_id: UUID) -> tuple[UUID, UUID] | None:
        together.wait()
        try:
            attempt = billing.start_payment(Actor(user_id), DEMO.charge, "simultaneous")
        except Conflict as exc:
            assert exc.code == "payment_in_progress"
            return None
        return user_id, attempt.id

    with ThreadPoolExecutor(max_workers=2) as threads:
        winners = [
            result for result in threads.map(pay, (DEMO.resident, DEMO.co_resident)) if result
        ]
    assert len(winners) == 1
    winner, payment_id = winners[0]
    result = billing.simulate(Actor(winner), payment_id, PaymentOutcome.SUCCEEDED)
    assert result.amount_minor == 160050
    assert billing.start_payment(Actor(winner), DEMO.charge, "simultaneous").id == payment_id
    with engine.connect() as conn:
        args = {"id": DEMO.charge}
        assert conn.scalar(text("SELECT count(*) FROM payment WHERE charge_id=:id"), args) == 1
        assert conn.scalar(text("SELECT count(*) FROM outbox WHERE aggregate_id=:id"), args) == 1


def test_constraints_and_rollback_protect_the_stored_state(migrated_postgres: Engine) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    uow = PgUnitOfWork(engine)
    identifier = uuid4()
    password_hash = ArgonPasswords().hash(PASSWORD)
    with pytest.raises(RuntimeError, match="abort"):
        with uow.transaction() as work:
            work.access.save_user(User(identifier, "rollback@hms.example", password_hash))
            raise RuntimeError("abort")
    with uow.transaction() as work:
        assert work.access.user(identifier) is None

    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text("""
                INSERT INTO payment(id,charge_id,actor_id,amount_minor,created_at,status,version)
                VALUES (:id,:charge,:actor,135050,now(),'pending',1)
                """),
                {"id": uuid4(), "charge": DEMO.paid_charge, "actor": DEMO.resident},
            )
    with pytest.raises(Conflict, match="database_conflict"):
        with uow.transaction() as work:
            work.access.save_user(User(identifier, "resident@hms.example", password_hash))
