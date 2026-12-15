"""Resolve overdue demo payments independently of HTTP traffic."""

import logging
from time import sleep

from hms.application.billing import BillingService
from hms.application.ports import Clock
from hms.config import Settings
from hms.domain.billing import PAYMENT_WAIT
from hms.infrastructure.clock import SystemClock
from hms.infrastructure.database import PgUnitOfWork, StorageUnavailable, build_engine
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from hms.progress import pulse

DUE = """
SELECT id FROM payment WHERE status='pending' AND created_at<=:cutoff
ORDER BY created_at,id LIMIT 100
"""


def expire_batch(engine: Engine, clock: Clock) -> int:
    with engine.connect() as conn:
        ids = conn.scalars(text(DUE), {"cutoff": clock.now() - PAYMENT_WAIT}).all()
    billing = BillingService(PgUnitOfWork(engine), clock)
    for identifier in ids:
        # Re-read after locking the charge. Concurrent completion wins exactly once.
        pulse()
        billing.expire_payment(identifier)
    return len(ids)


def main() -> None:
    settings = Settings()  # type: ignore[call-arg]
    engine = build_engine(settings.database_url.get_secret_value())
    try:
        while True:
            pulse()
            try:
                if expire_batch(engine, SystemClock()) == 100:
                    continue
            except (SQLAlchemyError, StorageUnavailable):
                logging.warning("Payment expiry unavailable, retrying")
            sleep(30)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
