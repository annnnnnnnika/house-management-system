"""Integration contracts and retry policy. No transport dependencies."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

PAYMENT_OK = "PaymentSucceeded"
PAYMENT_FAILED = "PaymentFailed"
REPORT = "ReportPublished"
SUBJECTS = {
    PAYMENT_OK: "Демо-оплата подтверждена",
    PAYMENT_FAILED: "Демо-оплата не выполнена",
    REPORT: "Опубликован отчёт о расходах дома",
}
DELAYS = (5, 30, 120)


@dataclass(frozen=True)
class Envelope:
    id: UUID
    event_type: str
    aggregate_id: UUID
    aggregate_version: int
    schema_version: int
    created_at: datetime
    payload: dict[str, Any]


class Mailer(Protocol):
    def send(self, event: Envelope, user: UUID, address: str) -> None: ...


class Invalidator(Protocol):
    def invalidate(self, key: str) -> None: ...


def retry_delay(attempt: int, temporary: bool) -> int | None:
    if temporary and 0 <= attempt < len(DELAYS):
        return DELAYS[attempt]
    return None
