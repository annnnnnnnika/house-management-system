from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from hms.domain.errors import Conflict, InvalidInput
from hms.domain.values import Money, Period, name_key

MAX_TITLE = 120
MAX_BODY = 4_000


class ReportStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    SUPERSEDED = "superseded"


@dataclass(frozen=True, slots=True)
class Expense:
    id: UUID
    category: str
    explanation: str
    amount: Money


@dataclass(frozen=True, slots=True)
class Report:
    id: UUID
    house_id: UUID
    period: Period
    revision: int
    expenses: tuple[Expense, ...]
    previous_report_id: UUID | None = None
    replacement_reason: str | None = None
    version: int = 1
    status: ReportStatus = ReportStatus.DRAFT

    def __post_init__(self) -> None:
        keys = tuple(name_key(expense.category) for expense in self.expenses)
        if "" in keys or len(set(keys)) != len(keys):
            raise InvalidInput("invalid_expense_categories")
        if self.expenses:
            Money(self.total_minor)

    @property
    def total_minor(self) -> int:
        return sum(expense.amount.minor for expense in self.expenses)

    def share_basis_points(self, expense: Expense) -> int:
        if expense not in self.expenses:
            raise InvalidInput("expense_not_in_report")
        total = self.total_minor
        return (2 * expense.amount.minor * 10_000 + total) // (2 * total)

    def revise(self, expenses: tuple[Expense, ...], expected_version: int) -> Report:
        if self.status is not ReportStatus.DRAFT:
            raise Conflict("report_not_draft")
        if expected_version != self.version:
            raise Conflict("stale_version")
        return replace(self, expenses=expenses, version=self.version + 1)

    def draft_revision(self, id: UUID, number: int, reason: str) -> Report:
        if self.status is not ReportStatus.PUBLISHED:
            raise Conflict("report_not_current")
        if not reason.strip():
            raise InvalidInput("replacement_reason_required")
        return Report(
            id,
            self.house_id,
            self.period,
            number,
            self.expenses,
            previous_report_id=self.id,
            replacement_reason=reason.strip(),
        )

    def publish(self, predecessor: Report | None) -> Report:
        if self.status is not ReportStatus.DRAFT:
            raise Conflict("report_not_draft")
        if not self.expenses:
            raise InvalidInput("expenses_required")
        current_id = predecessor.id if predecessor else None
        if current_id != self.previous_report_id:
            raise Conflict("report_predecessor_changed")
        return replace(self, status=ReportStatus.PUBLISHED, version=self.version + 1)

    def supersede(self) -> Report:
        if self.status is not ReportStatus.PUBLISHED:
            raise Conflict("report_not_current")
        return replace(self, status=ReportStatus.SUPERSEDED, version=self.version + 1)


class AnnouncementStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


@dataclass(frozen=True, slots=True)
class Announcement:
    id: UUID
    house_id: UUID
    title: str
    body: str
    version: int = 1
    status: AnnouncementStatus = AnnouncementStatus.DRAFT
    published_at: datetime | None = None
    archived_at: datetime | None = None

    def __post_init__(self) -> None:
        title = self.title.strip()
        body = self.body.strip()
        if not 1 <= len(title) <= MAX_TITLE or not 1 <= len(body) <= MAX_BODY:
            raise InvalidInput("invalid_announcement_text")
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "body", body)

    def revise(self, title: str, body: str, expected_version: int) -> Announcement:
        if self.status is not AnnouncementStatus.DRAFT:
            raise Conflict("announcement_not_draft")
        if expected_version != self.version:
            raise Conflict("stale_version")
        return replace(self, title=title, body=body, version=self.version + 1)

    def publish(self, now: datetime) -> Announcement:
        if self.status is not AnnouncementStatus.DRAFT:
            raise Conflict("announcement_not_draft")
        return replace(
            self, status=AnnouncementStatus.PUBLISHED, published_at=now, version=self.version + 1
        )

    def archive(self, now: datetime) -> Announcement:
        if self.status is AnnouncementStatus.ARCHIVED:
            return self
        if self.status is not AnnouncementStatus.PUBLISHED:
            raise Conflict("announcement_not_published")
        return replace(
            self, status=AnnouncementStatus.ARCHIVED, archived_at=now, version=self.version + 1
        )
