from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from hms.application.idempotency import remember, replay
from hms.application.ports import Actor, Audit, Clock, Event, IdFactory, UnitOfWork, Work
from hms.application.security import (
    is_member,
    load_account,
    require_billing_read,
    require_member,
    require_role,
)
from hms.domain.access import Account, Role
from hms.domain.billing import (
    Charge,
    ChargeLine,
    ChargeStatus,
    Payment,
    PaymentOutcome,
    PaymentStatus,
)
from hms.domain.errors import Conflict, HiddenResource
from hms.domain.values import Period


def get_charge(work: Work, id: UUID, *, lock: bool = False) -> Charge:
    charge = work.billing.charge(id, lock=lock)
    if charge is None:
        raise HiddenResource("charge_not_found")
    return charge


def get_attempt(work: Work, id: UUID, *, lock: bool = False) -> Payment:
    attempt = work.billing.payment(id, lock=lock)
    if attempt is None:
        raise HiddenResource("payment_not_found")
    return attempt


@dataclass(frozen=True, slots=True)
class PaymentView:
    id: UUID
    charge_id: UUID
    amount_minor: int
    created_at: datetime
    status: PaymentStatus
    reason: str | None
    can_simulate: bool

    @classmethod
    def from_attempt(cls, attempt: Payment, *, simulator: UUID | None = None) -> PaymentView:
        return cls(
            attempt.id,
            attempt.charge_id,
            attempt.amount.minor,
            attempt.created_at,
            attempt.status,
            attempt.reason,
            attempt.status is PaymentStatus.PENDING and attempt.actor_id == simulator,
        )


class BillingService:
    def __init__(
        self, uow: UnitOfWork, clock: Clock, ids: IdFactory = uuid4, *, demo_enabled: bool = False
    ) -> None:
        self.uow = uow
        self.clock = clock
        self.ids = ids
        self.demo_enabled = demo_enabled

    def create_charge(
        self, actor: Actor, account_id: UUID, period: Period, lines: tuple[ChargeLine, ...]
    ) -> Charge:
        with self.uow.transaction() as work:
            account = load_account(work.access, account_id, lock=True)
            require_role(work.access, actor, account.house_id, Role.SPECIALIST)
            if any(charge.period == period for charge in work.billing.charges(account_id)):
                raise Conflict("charge_period_exists")
            charge = Charge(self.ids(), account_id, period, lines)
            work.billing.save_charge(charge)
        return charge

    def revise_charge(
        self, actor: Actor, id: UUID, lines: tuple[ChargeLine, ...], expected_version: int
    ) -> Charge:
        with self.uow.transaction() as work:
            charge = self._charge_for_specialist(work, actor, id)
            revised = charge.revise(lines, expected_version)
            work.billing.save_charge(revised)
        return revised

    def publish_charge(self, actor: Actor, id: UUID, key: str, expected_version: int) -> Charge:
        operation = "charge.publish"
        with self.uow.transaction() as work:
            charge = self._charge_for_specialist(work, actor, id)
            now = self.clock.now()
            target = f"{id}:{expected_version}"
            prior = replay(work.journal, actor, operation, key, target, now, Charge)
            if prior is not None:
                return prior
            if charge.version != expected_version:
                raise Conflict("stale_version")
            published = charge.publish()
            work.billing.save_charge(published)
            work.journal.audit(Audit(actor.id, "charge_published", id, now, actor.request_id))
            remember(work.journal, actor, operation, key, target, published, now)
        return published

    def charge_detail(self, actor: Actor, id: UUID) -> Charge:
        return self.charge_state(actor, id)[0]

    def charge_state(self, actor: Actor, id: UUID) -> tuple[Charge, bool]:
        with self.uow.transaction(snapshot=True) as work:
            charge = get_charge(work, id)
            account = load_account(work.access, charge.account_id)
            specialist = require_billing_read(work.access, actor, account)
            if charge.status is ChargeStatus.DRAFT and not specialist:
                raise HiddenResource("charge_not_found")
            pending = work.billing.pending_payment(id)
            return charge, pending is not None and pending.expire(self.clock.now()) is pending

    def list_charges(
        self,
        actor: Actor,
        account_id: UUID,
        period: Period | None = None,
        status: ChargeStatus | None = None,
    ) -> tuple[Charge, ...]:
        with self.uow.transaction(snapshot=True) as work:
            account = load_account(work.access, account_id)
            specialist = require_billing_read(work.access, actor, account)
            return tuple(
                sorted(
                    (
                        charge
                        for charge in work.billing.charges(account_id)
                        if (specialist or charge.status is not ChargeStatus.DRAFT)
                        and (period is None or charge.period == period)
                        and (status is None or charge.status is status)
                    ),
                    key=lambda charge: (charge.period, charge.id),
                    reverse=True,
                )
            )

    def start_payment(self, actor: Actor, charge_id: UUID, key: str) -> PaymentView:
        if not self.demo_enabled:
            raise HiddenResource("payment_not_found")
        operation = "payment.start"
        with self.uow.transaction() as work:
            charge = get_charge(work, charge_id, lock=True)
            require_member(work.access, actor, charge.account_id)
            if charge.status is ChargeStatus.DRAFT:
                raise HiddenResource("charge_not_found")
            now = self.clock.now()
            prior = replay(work.journal, actor, operation, key, charge_id, now, Payment)
            if prior is not None:
                return PaymentView.from_attempt(prior, simulator=actor.id)
            pending = work.billing.pending_payment(charge_id, lock=True)
            if pending is not None:
                expired = pending.expire(now)
                if expired is pending:
                    raise Conflict("payment_in_progress")
                charge = self._persist_resolution(work, charge, expired)
            payment = charge.start_payment(self.ids(), actor.id, now)
            work.billing.save_payment(payment)
            remember(work.journal, actor, operation, key, charge_id, payment, now)
        return PaymentView.from_attempt(payment, simulator=actor.id)

    def simulate(self, actor: Actor, id: UUID, outcome: PaymentOutcome) -> PaymentView:
        if not self.demo_enabled:
            raise HiddenResource("payment_not_found")
        with self.uow.transaction() as work:
            charge, attempt = self._lock_attempt(work, id)
            require_member(work.access, actor, charge.account_id)
            if attempt.actor_id != actor.id:
                raise HiddenResource("payment_not_found")
            now = self.clock.now()
            expired = attempt.expire(now)
            result = expired if expired is not attempt else attempt.finish(outcome, now)
            if result is not attempt:
                self._persist_resolution(work, charge, result)
        # Commit expiration and its event before reporting a conflicting outcome.
        if expired is not attempt:
            result.finish(outcome, now)
        return PaymentView.from_attempt(result)

    def expire_payment(self, id: UUID) -> PaymentView:
        with self.uow.transaction() as work:
            charge, attempt = self._lock_attempt(work, id)
            result = attempt.expire(self.clock.now())
            if result is not attempt:
                self._persist_resolution(work, charge, result)
        return PaymentView.from_attempt(result)

    def payment_detail(self, actor: Actor, id: UUID) -> PaymentView:
        with self.uow.transaction(snapshot=True) as work:
            attempt = get_attempt(work, id)
            charge = get_charge(work, attempt.charge_id)
            account = load_account(work.access, charge.account_id)
            simulator = self._simulator(work, actor, account)
        return PaymentView.from_attempt(attempt.expire(self.clock.now()), simulator=simulator)

    def _simulator(self, work: Work, actor: Actor, account: Account) -> UUID | None:
        specialist = require_billing_read(work.access, actor, account)
        if self.demo_enabled and (not specialist or is_member(work.access, actor, account.id)):
            return actor.id
        return None

    def history(
        self,
        actor: Actor,
        account_id: UUID,
        period: Period | None = None,
        status: PaymentStatus | None = None,
    ) -> tuple[PaymentView, ...]:
        with self.uow.transaction(snapshot=True) as work:
            account = load_account(work.access, account_id)
            simulator = self._simulator(work, actor, account)
            now = self.clock.now()
            visible = (a.expire(now) for a in work.billing.account_payments(account_id, period))
            attempts = (a for a in visible if status is None or a.status is status)
            return tuple(
                PaymentView.from_attempt(attempt, simulator=simulator)
                for attempt in sorted(attempts, key=lambda a: (a.created_at, a.id), reverse=True)
            )

    @staticmethod
    def _charge_for_specialist(work: Work, actor: Actor, id: UUID) -> Charge:
        charge = get_charge(work, id, lock=True)
        account = load_account(work.access, charge.account_id)
        require_role(work.access, actor, account.house_id, Role.SPECIALIST)
        return charge

    @staticmethod
    def _lock_attempt(work: Work, id: UUID) -> tuple[Charge, Payment]:
        first_read = get_attempt(work, id)
        charge = get_charge(work, first_read.charge_id, lock=True)
        return charge, get_attempt(work, id, lock=True)

    def _persist_resolution(self, work: Work, charge: Charge, payment: Payment) -> Charge:
        updated = charge.record_payment(payment)
        work.billing.save_payment(payment)
        work.billing.save_charge(updated)
        event = "PaymentSucceeded" if payment.status is PaymentStatus.SUCCEEDED else "PaymentFailed"
        work.journal.event(
            Event(
                self.ids(),
                event,
                charge.id,
                updated.version,
                (
                    ("charge_id", str(charge.id)),
                    ("payment_id", str(payment.id)),
                    ("account_id", str(charge.account_id)),
                    ("amount_minor", payment.amount.minor),
                    ("reason", payment.reason),
                ),
            )
        )
        return updated
