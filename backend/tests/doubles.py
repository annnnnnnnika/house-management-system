from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from threading import RLock
from uuid import UUID

from hms.application.ports import Audit, Event, Receipt, Work
from hms.domain.access import Account, Invitation, Membership, Role, StaffGrant, User
from hms.domain.billing import Charge, Payment, PaymentStatus
from hms.domain.publications import Announcement, Report
from hms.domain.values import Period


@dataclass
class ManualClock:
    current: datetime

    def now(self) -> datetime:
        return self.current


class TestPasswordHasher:
    __test__ = False

    def hash(self, password: str) -> str:
        # Fixed test result with no storage of the provided password.
        return "test-only-hash"


@dataclass
class MemoryStore:
    users: dict[UUID, User] = field(default_factory=dict)
    accounts: dict[UUID, Account] = field(default_factory=dict)
    links: dict[UUID, Membership] = field(default_factory=dict)
    invites: dict[UUID, Invitation] = field(default_factory=dict)
    grants: list[StaffGrant] = field(default_factory=list)
    charges_by_id: dict[UUID, Charge] = field(default_factory=dict)
    payments_by_id: dict[UUID, Payment] = field(default_factory=dict)
    reports_by_id: dict[UUID, Report] = field(default_factory=dict)
    announcements_by_id: dict[UUID, Announcement] = field(default_factory=dict)
    receipts: dict[tuple[UUID, str, str], Receipt] = field(default_factory=dict)
    audits: list[Audit] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)

    @property
    def access(self) -> MemoryStore:
        return self

    @property
    def billing(self) -> MemoryStore:
        return self

    @property
    def publications(self) -> MemoryStore:
        return self

    @property
    def journal(self) -> MemoryStore:
        return self

    def user(self, id: UUID) -> User | None:
        return self.users.get(id)

    def lock_user(self, id: UUID) -> None:
        # The in-memory transaction already serializes all writers.
        pass

    def user_by_email(self, email: str) -> User | None:
        return next((u for u in self.users.values() if u.email == email), None)

    def save_user(self, user: User) -> None:
        self.users[user.id] = user

    def account(self, id: UUID, *, lock: bool = False) -> Account | None:
        return self.accounts.get(id)

    def lock_house(self, id: UUID) -> None:
        pass

    def has_role(self, user_id: UUID, house_id: UUID, role: Role) -> bool:
        return any(
            g.user_id == user_id
            and g.house_id == house_id
            and g.role is role
            and g.revoked_at is None
            for g in self.grants
        )

    def has_house_membership(self, user_id: UUID, house_id: UUID) -> bool:
        return any(
            m.user_id == user_id
            and m.revoked_at is None
            and (account := self.account(m.account_id)) is not None
            and account.active
            and account.house_id == house_id
            for m in self.links.values()
        )

    def membership(self, id: UUID) -> Membership | None:
        return self.links.get(id)

    def memberships(self, user_id: UUID) -> tuple[Membership, ...]:
        return tuple(m for m in self.links.values() if m.user_id == user_id)

    def invitation_by_hash(self, token_hash: str) -> Invitation | None:
        return next((i for i in self.invites.values() if i.token_hash == token_hash), None)

    def unused_invitation(self, account_id: UUID, email: str) -> Invitation | None:
        return next(
            (
                i
                for i in self.invites.values()
                if i.account_id == account_id
                and i.email == email
                and i.used_at is None
                and i.revoked_at is None
            ),
            None,
        )

    def save_invitation(self, invitation: Invitation) -> None:
        self.invites[invitation.id] = invitation

    def save_membership(self, membership: Membership) -> None:
        self.links[membership.id] = membership

    def charge(self, id: UUID, *, lock: bool = False) -> Charge | None:
        return self.charges_by_id.get(id)

    def charges(self, account_id: UUID) -> tuple[Charge, ...]:
        return tuple(c for c in self.charges_by_id.values() if c.account_id == account_id)

    def save_charge(self, charge: Charge) -> None:
        self.charges_by_id[charge.id] = charge

    def payment(self, id: UUID, *, lock: bool = False) -> Payment | None:
        return self.payments_by_id.get(id)

    def pending_payment(self, charge_id: UUID, *, lock: bool = False) -> Payment | None:
        return next(
            (
                p
                for p in self.payments_by_id.values()
                if p.charge_id == charge_id and p.status is PaymentStatus.PENDING
            ),
            None,
        )

    def account_payments(self, account_id: UUID, period: Period | None) -> tuple[Payment, ...]:
        ids = {c.id for c in self.charges(account_id) if period is None or c.period == period}
        return tuple(p for p in self.payments_by_id.values() if p.charge_id in ids)

    def save_payment(self, payment: Payment) -> None:
        self.payments_by_id[payment.id] = payment

    def report(self, id: UUID) -> Report | None:
        return self.reports_by_id.get(id)

    def reports(self, house_id: UUID, period: Period | None) -> tuple[Report, ...]:
        return tuple(
            r
            for r in self.reports_by_id.values()
            if r.house_id == house_id and (period is None or r.period == period)
        )

    def save_report(self, report: Report) -> None:
        self.reports_by_id[report.id] = report

    def announcement(self, id: UUID) -> Announcement | None:
        return self.announcements_by_id.get(id)

    def announcements(self, house_id: UUID) -> tuple[Announcement, ...]:
        return tuple(a for a in self.announcements_by_id.values() if a.house_id == house_id)

    def save_announcement(self, announcement: Announcement) -> None:
        self.announcements_by_id[announcement.id] = announcement

    def receipt_for_update(self, actor_id: UUID, operation: str, key: str) -> Receipt | None:
        return self.receipts.get((actor_id, operation, key))

    def save_receipt(self, receipt: Receipt) -> None:
        self.receipts[receipt.actor_id, receipt.operation, receipt.key] = receipt

    def audit(self, entry: Audit) -> None:
        self.audits.append(entry)

    def event(self, event: Event) -> None:
        self.events.append(event)


class MemoryUnit:
    def __init__(self) -> None:
        self.state = MemoryStore()
        self.lock = RLock()

    @contextmanager
    def transaction(self, *, snapshot: bool = False) -> Iterator[Work]:
        with self.lock:
            staged = deepcopy(self.state)
            yield staged
            self.state = staged
