import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import text
from sqlalchemy.engine import Connection, RowMapping

from hms.application.ports import Audit, Event, Outcome, Receipt
from hms.domain.access import Account, Invitation, Membership, Role, User
from hms.domain.billing import Charge, ChargeLine, ChargeStatus, Payment, PaymentStatus
from hms.domain.publications import Announcement, AnnouncementStatus, Expense, Report, ReportStatus
from hms.domain.values import Money, Period, name_key
from hms.infrastructure import sql

SNAPSHOTS: dict[str, TypeAdapter[Outcome]] = {
    cls.__name__: TypeAdapter(cls) for cls in (Charge, Payment, Report, Announcement)
}


class PgStore:
    """One transaction-scoped adapter implementing the four storage ports."""

    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    @property
    def access(self) -> "PgStore":
        return self

    @property
    def billing(self) -> "PgStore":
        return self

    @property
    def publications(self) -> "PgStore":
        return self

    @property
    def journal(self) -> "PgStore":
        return self

    def _one(self, query: str, **parameters: object) -> RowMapping | None:
        return self.connection.execute(text(query), parameters).mappings().one_or_none()

    def _rows(self, query: str, **parameters: object) -> Sequence[RowMapping]:
        return self.connection.execute(text(query), parameters).mappings().all()

    def _write(self, query: str, **parameters: object) -> None:
        self.connection.execute(text(query), parameters)

    def _batch(self, query: str, rows: list[dict[str, object]]) -> None:
        if rows:
            self.connection.execute(text(query), rows)

    def user(self, id: UUID) -> User | None:
        row = self._one(sql.USER, id=id)
        return User(row.id, row.email, row.password_hash, row.active) if row else None

    def lock_user(self, id: UUID) -> None:
        self._write(sql.LOCK_USER, id=id)

    def user_by_email(self, email: str) -> User | None:
        row = self._one(sql.USER_EMAIL, email=email)
        return User(row.id, row.email, row.password_hash, row.active) if row else None

    def save_user(self, user: User) -> None:
        self._write(
            sql.USER_ADD, id=user.id, email=user.email, hash=user.password_hash, active=user.active
        )

    def account(self, id: UUID, *, lock: bool = False) -> Account | None:
        row = self._one(sql.ACCOUNT_LOCK if lock else sql.ACCOUNT, id=id)
        return (
            Account(row.id, row.house_id, row.unit_id, row.number, row.closed_at is None)
            if row
            else None
        )

    def lock_house(self, id: UUID) -> None:
        self._write(sql.LOCK_HOUSE, id=id)

    def has_role(self, user_id: UUID, house_id: UUID, role: Role) -> bool:
        return self._one(sql.ROLE, user_id=user_id, house_id=house_id, role=role.value) is not None

    def has_house_membership(self, user_id: UUID, house_id: UUID) -> bool:
        return self._one(sql.HOUSE_MEMBERSHIP, user_id=user_id, house_id=house_id) is not None

    @staticmethod
    def _membership(row: RowMapping) -> Membership:
        return Membership(row.id, row.user_id, row.account_id, row.created_at, row.revoked_at)

    def membership(self, id: UUID) -> Membership | None:
        row = self._one(sql.MEMBERSHIP, id=id)
        return self._membership(row) if row else None

    def memberships(self, user_id: UUID) -> tuple[Membership, ...]:
        return tuple(self._membership(row) for row in self._rows(sql.MEMBERSHIPS, user_id=user_id))

    def save_membership(self, membership: Membership) -> None:
        self._write(sql.MEMBERSHIP_SAVE, **asdict(membership))

    @staticmethod
    def _invitation(row: RowMapping) -> Invitation:
        return Invitation(
            row.id,
            row.account_id,
            row.email,
            row.token_hash,
            row.expires_at,
            row.used_at,
            row.revoked_at,
        )

    def invitation_by_hash(self, token_hash: str) -> Invitation | None:
        row = self._one(sql.INVITATION_HASH, token_hash=token_hash)
        return self._invitation(row) if row else None

    def unused_invitation(self, account_id: UUID, email: str) -> Invitation | None:
        row = self._one(sql.INVITATION_UNUSED, account_id=account_id, email=email)
        return self._invitation(row) if row else None

    def save_invitation(self, invitation: Invitation) -> None:
        self._write(sql.INVITATION_SAVE, **asdict(invitation))

    def _charges(self, parents: Sequence[RowMapping]) -> tuple[Charge, ...]:
        if not parents:
            return ()
        lines: dict[UUID, list[ChargeLine]] = defaultdict(list)
        for row in self._rows(sql.CHARGE_LINES, ids=[item.id for item in parents]):
            lines[row.charge_id].append(ChargeLine(row.id, row.name, Money(row.amount_minor)))
        return tuple(
            Charge(
                row.id,
                row.account_id,
                Period(row.period.year, row.period.month),
                tuple(lines[row.id]),
                ChargeStatus(row.status),
                row.version,
            )
            for row in parents
        )

    def charge(self, id: UUID, *, lock: bool = False) -> Charge | None:
        row = self._one(sql.CHARGE_LOCK if lock else sql.CHARGE, id=id)
        return self._charges([row])[0] if row else None

    def charges(self, account_id: UUID) -> tuple[Charge, ...]:
        return self._charges(self._rows(sql.CHARGES, account_id=account_id))

    def save_charge(self, charge: Charge) -> None:
        self._write(
            sql.CHARGE_SAVE,
            id=charge.id,
            account_id=charge.account_id,
            period=date(charge.period.year, charge.period.month, 1),
            status=charge.status.value,
            total=charge.total_minor,
            version=charge.version,
        )
        if charge.status is ChargeStatus.DRAFT:
            self._write(sql.CHARGE_LINES_CLEAR, id=charge.id)
            self._batch(
                sql.CHARGE_LINE_ADD,
                [
                    {
                        "id": line.id,
                        "charge_id": charge.id,
                        "name": line.name,
                        "normalized": name_key(line.name),
                        "position": position,
                        "amount": line.amount.minor,
                    }
                    for position, line in enumerate(charge.lines)
                ],
            )

    @staticmethod
    def _payment(row: RowMapping) -> Payment:
        return Payment(
            row.id,
            row.charge_id,
            row.actor_id,
            Money(row.amount_minor),
            row.created_at,
            PaymentStatus(row.status),
            row.reason,
            row.resolved_at,
            row.version,
        )

    def payment(self, id: UUID, *, lock: bool = False) -> Payment | None:
        row = self._one(sql.PAYMENT_LOCK if lock else sql.PAYMENT, id=id)
        return self._payment(row) if row else None

    def pending_payment(self, charge_id: UUID, *, lock: bool = False) -> Payment | None:
        query = sql.PENDING_PAYMENT_LOCK if lock else sql.PENDING_PAYMENT
        row = self._one(query, charge_id=charge_id)
        return self._payment(row) if row else None

    def account_payments(self, account_id: UUID, period: Period | None) -> tuple[Payment, ...]:
        period_date = date(period.year, period.month, 1) if period else None
        return tuple(
            self._payment(row)
            for row in self._rows(sql.ACCOUNT_PAYMENTS, account_id=account_id, period=period_date)
        )

    def save_payment(self, payment: Payment) -> None:
        self._write(
            sql.PAYMENT_SAVE,
            id=payment.id,
            charge_id=payment.charge_id,
            actor_id=payment.actor_id,
            amount=payment.amount.minor,
            created_at=payment.created_at,
            status=payment.status.value,
            reason=payment.reason,
            resolved_at=payment.resolved_at,
            version=payment.version,
        )

    def _reports(self, parents: Sequence[RowMapping]) -> tuple[Report, ...]:
        if not parents:
            return ()
        expenses: dict[UUID, list[Expense]] = defaultdict(list)
        for item in self._rows(sql.EXPENSES, ids=[row.id for row in parents]):
            expenses[item.report_id].append(
                Expense(item.id, item.category, item.explanation, Money(item.amount_minor))
            )
        return tuple(
            Report(
                row.id,
                row.house_id,
                Period(row.period.year, row.period.month),
                row.revision,
                tuple(expenses[row.id]),
                row.previous_report_id,
                row.replacement_reason,
                row.version,
                ReportStatus(row.status),
            )
            for row in parents
        )

    def report(self, id: UUID) -> Report | None:
        row = self._one(sql.REPORT, id=id)
        return self._reports([row])[0] if row else None

    def reports(self, house_id: UUID, period: Period | None) -> tuple[Report, ...]:
        return self._reports(
            self._rows(
                sql.REPORTS,
                house_id=house_id,
                period=date(period.year, period.month, 1) if period else None,
            )
        )

    def save_report(self, report: Report) -> None:
        self._write(
            sql.REPORT_SAVE,
            id=report.id,
            house_id=report.house_id,
            period=date(report.period.year, report.period.month, 1),
            revision=report.revision,
            previous_report_id=report.previous_report_id,
            replacement_reason=report.replacement_reason,
            version=report.version,
            status=report.status.value,
        )
        if report.status is ReportStatus.DRAFT:
            self._write(sql.EXPENSES_CLEAR, id=report.id)
            self._batch(
                sql.EXPENSE_ADD,
                [
                    {
                        "id": item.id,
                        "report_id": report.id,
                        "category": item.category,
                        "normalized": name_key(item.category),
                        "explanation": item.explanation,
                        "position": position,
                        "amount": item.amount.minor,
                    }
                    for position, item in enumerate(report.expenses)
                ],
            )

    @staticmethod
    def _announcement(row: RowMapping) -> Announcement:
        return Announcement(
            row.id,
            row.house_id,
            row.title,
            row.body,
            row.version,
            AnnouncementStatus(row.status),
            row.published_at,
            row.archived_at,
        )

    def announcement(self, id: UUID) -> Announcement | None:
        row = self._one(sql.ANNOUNCEMENT, id=id)
        return self._announcement(row) if row else None

    def announcements(self, house_id: UUID) -> tuple[Announcement, ...]:
        return tuple(
            self._announcement(row) for row in self._rows(sql.ANNOUNCEMENTS, house_id=house_id)
        )

    def save_announcement(self, announcement: Announcement) -> None:
        self._write(sql.ANNOUNCEMENT_SAVE, **asdict(announcement))

    def receipt_for_update(self, actor_id: UUID, operation: str, key: str) -> Receipt | None:
        self._write(sql.RECEIPT_LOCK, scope=f"{actor_id}:{operation}:{key}")
        row = self._one(sql.RECEIPT, actor_id=actor_id, operation=operation, key=key)
        if row is None:
            return None
        result = SNAPSHOTS[row.result_type].validate_python(row.result)
        return Receipt(actor_id, operation, key, row.fingerprint, result, row.expires_at)

    def save_receipt(self, receipt: Receipt) -> None:
        kind = type(receipt.result).__name__
        self._write(
            sql.RECEIPT_SAVE,
            actor_id=receipt.actor_id,
            operation=receipt.operation,
            key=receipt.key,
            fingerprint=receipt.fingerprint,
            expires_at=receipt.expires_at,
            kind=kind,
            result=SNAPSHOTS[kind].dump_json(receipt.result).decode(),
        )

    def audit(self, entry: Audit) -> None:
        self._write(sql.AUDIT_ADD, id=uuid4(), **asdict(entry))

    def event(self, event: Event) -> None:
        self._write(
            sql.OUTBOX_ADD,
            id=event.id,
            aggregate_id=event.aggregate_id,
            version=event.version,
            kind=event.kind,
            schema_version=event.schema_version,
            payload=json.dumps(dict(event.payload)),
        )
