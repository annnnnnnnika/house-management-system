from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from hms.domain.access import Account, Invitation, Membership, Role, User
from hms.domain.billing import Charge, Payment
from hms.domain.publications import Announcement, Report
from hms.domain.values import Period

type Outcome = Charge | Payment | Report | Announcement
type EventValue = str | int | None


class Clock(Protocol):
    def now(self) -> datetime: ...


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...


@dataclass(frozen=True, slots=True)
class Event:
    id: UUID
    kind: str
    aggregate_id: UUID
    version: int
    payload: tuple[tuple[str, EventValue], ...]
    schema_version: int = 1


@dataclass(frozen=True, slots=True)
class Audit:
    actor_id: UUID
    action: str
    resource_id: UUID
    time: datetime
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class Receipt:
    actor_id: UUID
    operation: str
    key: str
    fingerprint: str
    result: Outcome
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Actor:
    id: UUID
    request_id: str | None = None


class AccessStore(Protocol):
    def user(self, id: UUID) -> User | None: ...
    def lock_user(self, id: UUID) -> None: ...
    def user_by_email(self, email: str) -> User | None: ...
    def save_user(self, user: User) -> None: ...
    def account(self, id: UUID, *, lock: bool = False) -> Account | None: ...
    def lock_house(self, id: UUID) -> None: ...
    def has_role(self, user_id: UUID, house_id: UUID, role: Role) -> bool: ...
    def has_house_membership(self, user_id: UUID, house_id: UUID) -> bool: ...
    def membership(self, id: UUID) -> Membership | None: ...
    def memberships(self, user_id: UUID) -> tuple[Membership, ...]: ...
    def invitation_by_hash(self, token_hash: str) -> Invitation | None: ...
    def unused_invitation(self, account_id: UUID, email: str) -> Invitation | None: ...
    def save_invitation(self, invitation: Invitation) -> None: ...
    def save_membership(self, membership: Membership) -> None: ...


class BillingStore(Protocol):
    def charge(self, id: UUID, *, lock: bool = False) -> Charge | None: ...
    def charges(self, account_id: UUID) -> tuple[Charge, ...]: ...
    def save_charge(self, charge: Charge) -> None: ...
    def payment(self, id: UUID) -> Payment | None: ...
    def payments(self, charge_id: UUID) -> tuple[Payment, ...]: ...
    def save_payment(self, payment: Payment) -> None: ...


class PublicationStore(Protocol):
    def report(self, id: UUID) -> Report | None: ...
    def reports(self, house_id: UUID, period: Period) -> tuple[Report, ...]: ...
    def save_report(self, report: Report) -> None: ...
    def announcement(self, id: UUID) -> Announcement | None: ...
    def announcements(self, house_id: UUID) -> tuple[Announcement, ...]: ...
    def save_announcement(self, announcement: Announcement) -> None: ...


class Journal(Protocol):
    def receipt_for_update(self, actor_id: UUID, operation: str, key: str) -> Receipt | None:
        """Reserve the scoped key transactionally, including when no result exists."""
        ...

    def save_receipt(self, receipt: Receipt) -> None: ...
    def audit(self, entry: Audit) -> None: ...
    def event(self, event: Event) -> None: ...


class Work(Protocol):
    @property
    def access(self) -> AccessStore: ...

    @property
    def billing(self) -> BillingStore: ...

    @property
    def publications(self) -> PublicationStore: ...

    @property
    def journal(self) -> Journal: ...


class UnitOfWork(Protocol):
    def transaction(self) -> AbstractContextManager[Work]:
        """Commit on success. Roll back state, receipts and events together on error."""
        ...


type IdFactory = Callable[[], UUID]
