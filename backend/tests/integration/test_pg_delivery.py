from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from hms.api.dependencies import compose_services
from hms.application.delivery import Envelope
from hms.application.ports import Actor
from hms.domain.billing import PaymentOutcome
from hms.domain.publications import Expense
from hms.domain.values import Money, Period
from hms.infrastructure.credentials import ArgonPasswords
from hms.infrastructure.database import PgUnitOfWork
from hms.infrastructure.delivery import deliver, relay_one
from hms.infrastructure.seed import DEMO, seed_demo
from tests.http import PASSWORD


def test_outage_and_partial_delivery(migrated_postgres: Engine) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    service = compose_services(
        PgUnitOfWork(engine), ArgonPasswords(), demo_enabled=True
    ).publications
    actor = Actor(DEMO.representative)
    report = service.create_report(
        actor, DEMO.house, Period(2025, 5), (Expense(uuid4(), "Roof", "", Money(32)),)
    )
    service.publish_report(actor, report.id, "test", report.version)
    with pytest.raises(OSError):
        relay_one(engine, Mock(side_effect=OSError))
    events: list[Envelope] = []
    assert relay_one(engine, events.append)
    assert not relay_one(engine, events.append)
    event = events[0]
    cache, mail = Mock(), Mock()
    mail.send.side_effect = [None, OSError()]
    with pytest.raises(OSError):
        deliver(engine, "notify", event, mail, cache)
    first = mail.send.call_args_list[0]
    mail.send.side_effect = None
    deliver(engine, "notify", event, mail, cache)
    assert mail.send.call_args_list.count(first) == 1
    assert mail.send.call_count == 3
    deliver(engine, "notify", event, mail, cache)
    assert mail.send.call_count == 3
    deliver(engine, "invalidate", event, mail, cache)
    cache.invalidate.assert_not_called()
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM inbox")) == 4


def test_late_payment_and_revocation(migrated_postgres: Engine) -> None:
    engine = migrated_postgres
    seed_demo(engine, PASSWORD)
    service = compose_services(PgUnitOfWork(engine), ArgonPasswords(), demo_enabled=True).billing
    actor = Actor(DEMO.resident)
    events: list[Envelope] = []
    for outcome in (PaymentOutcome.FAILED, PaymentOutcome.SUCCEEDED):
        attempt = service.start_payment(actor, DEMO.charge, outcome.value)
        service.simulate(actor, attempt.id, outcome)
        assert relay_one(engine, events.append)
    mail, cache = Mock(), Mock()
    deliver(engine, "notify", events[0], mail, cache)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE membership SET revoked_at=now() WHERE user_id=:id"), {"id": actor.id}
        )
    deliver(engine, "notify", events[1], mail, cache)
    mail.send.assert_not_called()
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM inbox WHERE status='ignored'")) == 2


def test_unknown_event_is_ignored_once(migrated_postgres: Engine) -> None:
    from datetime import UTC, datetime

    mail, cache = Mock(), Mock()
    unknown = Envelope(uuid4(), "NewEvent", uuid4(), 1, 1, datetime.now(UTC), {})
    for _ in range(2):
        deliver(migrated_postgres, "notify", unknown, mail, cache)
    mail.send.assert_not_called()
    with migrated_postgres.connect() as conn:
        assert conn.scalars(text("SELECT status FROM inbox")).all() == ["ignored"]
