from dataclasses import replace
from uuid import UUID, uuid4

from hms.application.idempotency import remember, replay
from hms.application.ports import Actor, Audit, Clock, Event, IdFactory, UnitOfWork, Work
from hms.application.security import require_publication_read, require_role
from hms.domain.access import Role
from hms.domain.errors import Conflict, HiddenResource
from hms.domain.publications import Announcement, AnnouncementStatus, Expense, Report, ReportStatus
from hms.domain.values import Period


def get_report(work: Work, id: UUID) -> Report:
    report = work.publications.report(id)
    if report is None:
        raise HiddenResource("report_not_found")
    return report


def get_announcement(work: Work, id: UUID) -> Announcement:
    announcement = work.publications.announcement(id)
    if announcement is None:
        raise HiddenResource("announcement_not_found")
    return announcement


class PublicationService:
    def __init__(self, uow: UnitOfWork, clock: Clock, ids: IdFactory = uuid4) -> None:
        self.uow = uow
        self.clock = clock
        self.ids = ids

    def create_report(
        self, actor: Actor, house_id: UUID, period: Period, expenses: tuple[Expense, ...]
    ) -> Report:
        with self.uow.transaction() as work:
            require_role(work.access, actor, house_id, Role.REPRESENTATIVE)
            work.access.lock_house(house_id)
            if work.publications.reports(house_id, period):
                raise Conflict("report_period_exists")
            report = Report(self.ids(), house_id, period, 1, expenses)
            work.publications.save_report(report)
        return report

    def revise_report(
        self, actor: Actor, id: UUID, expenses: tuple[Expense, ...], expected_version: int
    ) -> Report:
        with self.uow.transaction() as work:
            report = self._report_for_write(work, actor, id)
            revised = report.revise(expenses, expected_version)
            work.publications.save_report(revised)
        return revised

    def create_revision(self, actor: Actor, id: UUID, reason: str) -> Report:
        with self.uow.transaction() as work:
            report = self._report_for_write(work, actor, id)
            existing = work.publications.reports(report.house_id, report.period)
            next_revision = max(r.revision for r in existing) + 1
            revision = report.draft_revision(self.ids(), next_revision, reason)
            revision = replace(
                revision,
                expenses=tuple(replace(expense, id=self.ids()) for expense in revision.expenses),
            )
            work.publications.save_report(revision)
        return revision

    def publish_report(self, actor: Actor, id: UUID, key: str, expected_version: int) -> Report:
        operation = "report.publish"
        with self.uow.transaction() as work:
            report = self._report_for_write(work, actor, id)
            now = self.clock.now()
            target = f"{id}:{expected_version}"
            prior = replay(work.journal, actor, operation, key, target, now, Report)
            if prior is not None:
                return prior
            if report.version != expected_version:
                raise Conflict("stale_version")
            predecessor = next(
                (
                    r
                    for r in work.publications.reports(report.house_id, report.period)
                    if r.status is ReportStatus.PUBLISHED
                ),
                None,
            )
            published = report.publish(predecessor)
            if predecessor is not None:
                work.publications.save_report(predecessor.supersede())
            work.publications.save_report(published)
            work.journal.audit(Audit(actor.id, "report_published", id, now, actor.request_id))
            work.journal.event(
                Event(
                    self.ids(),
                    "ReportPublished",
                    id,
                    published.version,
                    (
                        ("house_id", str(report.house_id)),
                        ("period", f"{report.period.year:04d}-{report.period.month:02d}"),
                        ("report_id", str(id)),
                        ("revision", report.revision),
                        ("previous_report_id", str(predecessor.id) if predecessor else None),
                    ),
                )
            )
            remember(work.journal, actor, operation, key, target, published, now)
        return published

    def report_detail(self, actor: Actor, id: UUID) -> Report:
        with self.uow.transaction(snapshot=True) as work:
            report = get_report(work, id)
            representative = require_publication_read(work.access, actor, report.house_id)
            if not representative and report.status is not ReportStatus.PUBLISHED:
                raise HiddenResource("report_not_found")
        return report

    def list_reports(
        self, actor: Actor, house_id: UUID, period: Period | None
    ) -> tuple[Report, ...]:
        with self.uow.transaction(snapshot=True) as work:
            representative = require_publication_read(work.access, actor, house_id)
            return tuple(
                sorted(
                    (
                        report
                        for report in work.publications.reports(house_id, period)
                        if representative or report.status is ReportStatus.PUBLISHED
                    ),
                    key=lambda r: (r.period, r.revision, r.id),
                    reverse=True,
                )
            )

    def create_announcement(
        self, actor: Actor, house_id: UUID, title: str, body: str
    ) -> Announcement:
        with self.uow.transaction() as work:
            require_role(work.access, actor, house_id, Role.REPRESENTATIVE)
            announcement = Announcement(self.ids(), house_id, title, body)
            work.publications.save_announcement(announcement)
        return announcement

    def revise_announcement(
        self, actor: Actor, id: UUID, title: str, body: str, expected_version: int
    ) -> Announcement:
        with self.uow.transaction() as work:
            announcement = self._announcement_for_write(work, actor, id)
            revised = announcement.revise(title, body, expected_version)
            work.publications.save_announcement(revised)
        return revised

    def publish_announcement(
        self, actor: Actor, id: UUID, key: str, expected_version: int
    ) -> Announcement:
        operation = "announcement.publish"
        with self.uow.transaction() as work:
            announcement = self._announcement_for_write(work, actor, id)
            now = self.clock.now()
            target = f"{id}:{expected_version}"
            prior = replay(work.journal, actor, operation, key, target, now, Announcement)
            if prior is not None:
                return prior
            if announcement.version != expected_version:
                raise Conflict("stale_version")
            published = announcement.publish(now)
            work.publications.save_announcement(published)
            work.journal.audit(Audit(actor.id, "announcement_published", id, now, actor.request_id))
            remember(work.journal, actor, operation, key, target, published, now)
        return published

    def archive_announcement(self, actor: Actor, id: UUID) -> Announcement:
        with self.uow.transaction() as work:
            announcement = self._announcement_for_write(work, actor, id)
            now = self.clock.now()
            archived = announcement.archive(now)
            if archived is not announcement:
                work.publications.save_announcement(archived)
                work.journal.audit(
                    Audit(actor.id, "announcement_archived", id, now, actor.request_id)
                )
        return archived

    def announcement_detail(self, actor: Actor, id: UUID) -> Announcement:
        with self.uow.transaction(snapshot=True) as work:
            announcement = get_announcement(work, id)
            representative = require_publication_read(work.access, actor, announcement.house_id)
            if not representative and announcement.status is not AnnouncementStatus.PUBLISHED:
                raise HiddenResource("announcement_not_found")
        return announcement

    def list_announcements(self, actor: Actor, house_id: UUID) -> tuple[Announcement, ...]:
        with self.uow.transaction(snapshot=True) as work:
            representative = require_publication_read(work.access, actor, house_id)
            return tuple(
                sorted(
                    (
                        a
                        for a in work.publications.announcements(house_id)
                        if representative or a.status is AnnouncementStatus.PUBLISHED
                    ),
                    key=lambda a: (a.published_at is not None, a.published_at, a.id),
                    reverse=True,
                )
            )

    @staticmethod
    def _report_for_write(work: Work, actor: Actor, id: UUID) -> Report:
        report = get_report(work, id)
        require_role(work.access, actor, report.house_id, Role.REPRESENTATIVE)
        work.access.lock_house(report.house_id)
        return get_report(work, id)

    @staticmethod
    def _announcement_for_write(work: Work, actor: Actor, id: UUID) -> Announcement:
        announcement = get_announcement(work, id)
        require_role(work.access, actor, announcement.house_id, Role.REPRESENTATIVE)
        work.access.lock_house(announcement.house_id)
        return get_announcement(work, id)
