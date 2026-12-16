from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from hms.api.dependencies import compose_services
from hms.application.ports import Actor
from hms.domain.access import User
from hms.domain.billing import ChargeLine, PaymentOutcome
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
    report = services.publications.list_reports(resident, DEMO.house, Period(2026, 11))[0]
    draft = services.publications.create_revision(representative, report.id, "Сверка расходов")
    expense = Expense(uuid4(), "Ремонт", "Замена освещения", Money(30000))
    revised = services.publications.revise_report(
        representative, draft.id, (expense,), draft.version
    )
    active = services.publications.publish_report(
        representative, revised.id, "activate", revised.version
    )
    assert services.publications.list_reports(resident, DEMO.house, Period(2026, 11)) == (active,)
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


@pytest.mark.parametrize("kind", ["charge", "report"])
def test_snapshot_survives_concurrent_draft_edit(migrated_postgres: Engine, kind: str) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    services = compose_services(PgUnitOfWork(engine), ArgonPasswords())
    billing, publications = services.billing, services.publications
    specialist, rep = Actor(DEMO.specialist), Actor(DEMO.representative)
    period = Period(2025, 3)
    charge = billing.create_charge(
        specialist, DEMO.account, period, (ChargeLine(uuid4(), "Свет", Money(1000)),)
    )
    report = publications.create_report(
        rep, DEMO.house, period, (Expense(uuid4(), "Свет", "", Money(1000)),)
    )
    table = "charge_line" if kind == "charge" else "expense"
    fired = False

    @event.listens_for(engine, "before_cursor_execute")
    def edit(conn: object, cursor: object, statement: str, *args: object) -> None:
        nonlocal fired
        if fired or not statement.startswith(f"SELECT * FROM {table} "):
            return
        fired = True
        if kind == "charge":
            billing.revise_charge(
                specialist, charge.id, (ChargeLine(uuid4(), "Свет", Money(2000)),), 1
            )
        else:
            publications.revise_report(
                rep, report.id, (Expense(uuid4(), "Свет", "", Money(2000)),), 1
            )

    def read() -> tuple[int, int]:
        record = (
            billing.charge_detail(specialist, charge.id)
            if kind == "charge"
            else publications.report_detail(rep, report.id)
        )
        return record.version, record.total_minor

    assert read() == (1, 1000)
    assert fired
    assert read() == (2, 2000)


def test_expiry_racing_confirmation_records_one_failure(migrated_postgres: Engine) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    billing = compose_services(PgUnitOfWork(engine), ArgonPasswords(), demo_enabled=True).billing
    actor = Actor(DEMO.resident)
    attempt = billing.start_payment(actor, DEMO.charge, "race")
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE payment SET created_at=now()-interval '15 minutes' WHERE id=:id"),
            {"id": attempt.id},
        )
    barrier = Barrier(2, timeout=5)

    def expire() -> None:
        barrier.wait()
        assert billing.expire_payment(attempt.id).reason == "expired"

    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(expire)
        barrier.wait()
        with pytest.raises(Conflict, match="payment_outcome_conflict"):
            billing.simulate(actor, attempt.id, PaymentOutcome.SUCCEEDED)
        worker.result()

    charge, pending = billing.charge_state(actor, DEMO.charge)
    assert not pending and charge.balance_minor == 160050
    with engine.connect() as conn:
        events = conn.scalars(
            text("SELECT event_type FROM outbox WHERE aggregate_id=:id"), {"id": DEMO.charge}
        )
        assert list(events) == ["PaymentFailed"]
    assert billing.start_payment(actor, DEMO.charge, "retry").id != attempt.id
