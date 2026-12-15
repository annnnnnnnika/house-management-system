from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from hms.domain.errors import Conflict, InvalidInput
from hms.domain.values import Money, Period, name_key

MAX_CHARGE_LINES = 50
PAYMENT_WAIT = timedelta(minutes=15)


class ChargeStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    PAID = "paid"


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class PaymentOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ChargeLine:
    id: UUID
    name: str
    amount: Money


@dataclass(frozen=True, slots=True)
class Payment:
    id: UUID
    charge_id: UUID
    actor_id: UUID
    amount: Money
    created_at: datetime
    status: PaymentStatus = PaymentStatus.PENDING
    reason: str | None = None
    resolved_at: datetime | None = None
    version: int = 1

    def expire(self, now: datetime) -> Payment:
        if self.status is PaymentStatus.PENDING and now >= self.created_at + PAYMENT_WAIT:
            return replace(
                self,
                status=PaymentStatus.FAILED,
                reason="expired",
                resolved_at=now,
                version=self.version + 1,
            )
        return self

    def finish(self, outcome: PaymentOutcome, now: datetime) -> Payment:
        status = PaymentStatus(outcome.value)
        if self.status is status:
            return self
        if self.status is not PaymentStatus.PENDING:
            raise Conflict("payment_outcome_conflict")
        return replace(
            self,
            status=status,
            reason="declined" if status is PaymentStatus.FAILED else None,
            resolved_at=now,
            version=self.version + 1,
        )


@dataclass(frozen=True, slots=True)
class Charge:
    id: UUID
    account_id: UUID
    period: Period
    lines: tuple[ChargeLine, ...] = ()
    status: ChargeStatus = ChargeStatus.DRAFT
    version: int = 1

    def __post_init__(self) -> None:
        keys = tuple(name_key(line.name) for line in self.lines)
        if len(keys) > MAX_CHARGE_LINES or "" in keys or len(set(keys)) != len(keys):
            raise InvalidInput("invalid_charge_lines")
        if self.lines:
            Money(self.total_minor)

    @property
    def total_minor(self) -> int:
        return sum(line.amount.minor for line in self.lines)

    @property
    def balance_minor(self) -> int:
        return 0 if self.status is ChargeStatus.PAID else self.total_minor

    def revise(self, lines: tuple[ChargeLine, ...], expected_version: int) -> Charge:
        if self.status is not ChargeStatus.DRAFT:
            raise Conflict("charge_not_draft")
        if expected_version != self.version:
            raise Conflict("stale_version")
        return replace(self, lines=lines, version=self.version + 1)

    def publish(self) -> Charge:
        if self.status is not ChargeStatus.DRAFT:
            raise Conflict("charge_not_draft")
        if not self.lines:
            raise InvalidInput("charge_lines_required")
        return replace(self, status=ChargeStatus.PUBLISHED, version=self.version + 1)

    def start_payment(self, payment_id: UUID, actor_id: UUID, now: datetime) -> Payment:
        if self.status is not ChargeStatus.PUBLISHED:
            raise Conflict("charge_not_payable")
        return Payment(payment_id, self.id, actor_id, Money(self.total_minor), now)

    def record_payment(self, payment: Payment) -> Charge:
        if (
            self.status is not ChargeStatus.PUBLISHED
            or payment.status is PaymentStatus.PENDING
            or self.id != payment.charge_id
            or payment.amount.minor != self.total_minor
        ):
            raise Conflict("payment_charge_mismatch")
        status = ChargeStatus.PAID if payment.status is PaymentStatus.SUCCEEDED else self.status
        return replace(self, status=status, version=self.version + 1)
