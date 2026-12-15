import re
from dataclasses import asdict
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, Query, Request, Response

from hms.api.auth import ACCESS_SECONDS, COOKIE, Tokens
from hms.api.errors import PreconditionRequired
from hms.api.models import (
    AnnouncementInput,
    ChargeDraft,
    ChargePatch,
    Credentials,
    Empty,
    InvitationRequest,
    Pagination,
    RedeemRequest,
    Registration,
    ReportDraft,
    ReportPatch,
    RevisionInput,
    charge_view,
    expenses,
    lines,
    page,
    period,
    report_view,
)
from hms.api.runtime import Principal, Runtime
from hms.application.access import AccessService
from hms.domain.access import Role
from hms.domain.billing import ChargeStatus, PaymentOutcome, PaymentStatus
from hms.domain.errors import Forbidden, InvalidInput
from hms.domain.publications import AnnouncementStatus, ReportStatus
from hms.domain.values import Period
from hms.infrastructure.clock import SystemClock
from hms.infrastructure.database import BoundUnitOfWork

router = APIRouter(prefix="/v1")
type Payload = dict[str, Any]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=24)]
Refresh = Annotated[str | None, Cookie(alias=COOKIE, max_length=128)]
PeriodQuery = Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


def pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Pagination:
    return Pagination(limit=limit, cursor=cursor)


Page = Annotated[Pagination, Depends(pagination)]


def origin(request: Request, rt: Runtime, *, required: bool = True) -> None:
    header = request.headers.get("Origin")
    if header is None and not required:
        return
    if header != rt.settings.public_origin:
        raise Forbidden("origin_not_allowed")


def peer(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def tokens(response: Response, rt: Runtime, issued: Tokens) -> Payload:
    response.set_cookie(
        COOKIE,
        issued.refresh,
        max_age=issued.max_age,
        httponly=True,
        secure=rt.settings.app_env == "production",
        samesite="strict",
        path="/v1/auth",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": issued.access, "token_type": "bearer", "expires_in": ACCESS_SECONDS}


def etag(response: Response, version: int) -> None:
    response.headers["ETag"] = f'"{version}"'


def expected(value: str | None) -> int:
    if value is None:
        raise PreconditionRequired("if_match_required")
    if not re.fullmatch(r'"[1-9][0-9]{0,18}"', value):
        raise InvalidInput("invalid_if_match")
    return int(value[1:-1])


def paginate(
    rows: list[Payload], spec: Page, request: Request, actor: Principal, rt: Runtime
) -> Payload:
    return page(rows, spec, request, actor.id, rt.settings.signing_secret.get_secret_value())


@router.post("/auth/register", status_code=201)
def register(body: Registration, response: Response, rt: Runtime) -> Payload:
    identifier = rt.services.access.register(body.email, body.password)
    response.headers["Location"] = "/v1/me"
    return rt.directory.user(identifier)


@router.post("/auth/token")
def login(body: Credentials, request: Request, response: Response, rt: Runtime) -> Payload:
    origin(request, rt, required=False)
    return tokens(response, rt, rt.auth.authenticate(body.email, body.password, peer(request)))


@router.post("/auth/refresh")
def refresh(
    request: Request, response: Response, rt: Runtime, hms_refresh: Refresh = None
) -> Payload:
    origin(request, rt)
    return tokens(response, rt, rt.auth.refresh(hms_refresh or ""))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, rt: Runtime, hms_refresh: Refresh = None) -> None:
    origin(request, rt)
    rt.auth.logout(hms_refresh or "")
    response.delete_cookie(
        COOKIE,
        path="/v1/auth",
        httponly=True,
        samesite="strict",
        secure=rt.settings.app_env == "production",
    )


@router.get("/me")
def me(actor: Principal, rt: Runtime) -> Payload:
    return rt.directory.user(actor.id)


@router.get("/me/accounts")
def my_accounts(request: Request, paging: Page, actor: Principal, rt: Runtime) -> Payload:
    return paginate(rt.directory.my_accounts(actor), paging, request, actor, rt)


@router.get("/me/houses")
def my_houses(request: Request, paging: Page, actor: Principal, rt: Runtime) -> Payload:
    return paginate(rt.directory.my_houses(actor), paging, request, actor, rt)


@router.post("/accounts/{id}/invitations")
def issue_invitation(
    id: UUID,
    body: InvitationRequest,
    response: Response,
    actor: Principal,
    rt: Runtime,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    response.headers["Cache-Control"] = "no-store"
    return asdict(rt.services.access.issue_invitation(actor, id, body.email))


@router.post("/invitations/redeem")
def redeem(body: RedeemRequest, request: Request, actor: Principal, rt: Runtime) -> Payload:
    return asdict(
        rt.auth.guard_invitation(
            actor.id,
            peer(request),
            lambda conn: AccessService(
                BoundUnitOfWork(conn), SystemClock(), rt.passwords
            ).redeem_invitation(actor, body.code),
        )
    )


@router.get("/accounts/{id}/memberships")
def memberships(id: UUID, request: Request, paging: Page, actor: Principal, rt: Runtime) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    return paginate(rt.directory.memberships(actor, id), paging, request, actor, rt)


@router.delete("/memberships/{id}", status_code=204)
def revoke(id: UUID, actor: Principal, rt: Runtime, confirm_last: bool = False) -> None:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    rt.services.access.revoke_membership(actor, id, confirm_last=confirm_last)


@router.get("/houses/{id}/accounts")
def house_accounts(
    id: UUID,
    request: Request,
    paging: Page,
    actor: Principal,
    rt: Runtime,
    number: Annotated[str | None, Query(max_length=64)] = None,
) -> Payload:
    return paginate(rt.directory.house_accounts(actor, id, number), paging, request, actor, rt)


@router.get("/accounts/{id}/charges")
def charges(
    id: UUID,
    request: Request,
    paging: Page,
    actor: Principal,
    rt: Runtime,
    period: PeriodQuery = None,
    status: ChargeStatus | None = None,
) -> Payload:
    parsed = parse_period(period)
    records = rt.services.billing.list_charges(actor, id, parsed, status)
    return paginate([charge_view(c, detail=False) for c in records], paging, request, actor, rt)


def parse_period(value: str | None) -> Period | None:
    return period(value) if value is not None else None


@router.post("/accounts/{id}/charges", status_code=201)
def create_charge(
    id: UUID,
    body: ChargeDraft,
    response: Response,
    actor: Principal,
    rt: Runtime,
) -> Payload:
    rt.directory.require_role(actor, Role.SPECIALIST)
    charge = rt.services.billing.create_charge(actor, id, period(body.period), lines(body))
    response.headers["Location"] = f"/v1/charges/{charge.id}"
    etag(response, charge.version)
    return charge_view(charge)


@router.get("/charges/{id}")
def charge_detail(id: UUID, response: Response, actor: Principal, rt: Runtime) -> Payload:
    charge = rt.services.billing.charge_detail(actor, id)
    etag(response, charge.version)
    return charge_view(charge)


@router.patch("/charges/{id}")
def edit_charge(
    id: UUID,
    body: ChargePatch,
    response: Response,
    actor: Principal,
    rt: Runtime,
    if_match: IfMatch = None,
) -> Payload:
    rt.directory.require_role(actor, Role.SPECIALIST)
    charge = rt.services.billing.revise_charge(actor, id, lines(body), expected(if_match))
    etag(response, charge.version)
    return charge_view(charge)


@router.post("/charges/{id}/publish")
def publish_charge(
    id: UUID,
    key: Key,
    response: Response,
    actor: Principal,
    rt: Runtime,
    body: Empty | None = None,
) -> Payload:
    rt.directory.require_role(actor, Role.SPECIALIST)
    charge = rt.services.billing.publish_charge(actor, id, key)
    etag(response, charge.version)
    return charge_view(charge)


@router.post("/charges/{id}/payments", status_code=201)
def start_payment(
    id: UUID,
    key: Key,
    response: Response,
    actor: Principal,
    rt: Runtime,
    body: Empty | None = None,
) -> Payload:
    payment = rt.services.billing.start_payment(actor, id, key)
    response.headers["Location"] = f"/v1/payments/{payment.id}"
    return asdict(payment)


@router.get("/payments/{id}")
def payment_detail(id: UUID, actor: Principal, rt: Runtime) -> Payload:
    return asdict(rt.services.billing.payment_detail(actor, id))


@router.get("/accounts/{id}/payments")
def payments(
    id: UUID,
    request: Request,
    paging: Page,
    actor: Principal,
    rt: Runtime,
    period: PeriodQuery = None,
    status: PaymentStatus | None = None,
) -> Payload:
    records = rt.services.billing.history(actor, id, parse_period(period), status)
    return paginate([asdict(p) for p in records], paging, request, actor, rt)


class Simulation(Empty):
    outcome: PaymentOutcome


@router.post("/payments/{id}/simulate")
def simulate(id: UUID, body: Simulation, actor: Principal, rt: Runtime) -> Payload:
    return asdict(rt.services.billing.simulate(actor, id, body.outcome))


@router.get("/houses/{id}/reports")
def reports(
    id: UUID,
    request: Request,
    paging: Page,
    actor: Principal,
    rt: Runtime,
    period: PeriodQuery = None,
    status: ReportStatus | None = None,
) -> Payload:
    records = rt.services.publications.list_reports(actor, id, parse_period(period))
    rows = [report_view(r, detail=False) for r in records if status is None or r.status is status]
    return paginate(rows, paging, request, actor, rt)


@router.post("/houses/{id}/reports", status_code=201)
def create_report(
    id: UUID,
    body: ReportDraft,
    response: Response,
    actor: Principal,
    rt: Runtime,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    report = rt.services.publications.create_report(actor, id, period(body.period), expenses(body))
    response.headers["Location"] = f"/v1/reports/{report.id}"
    etag(response, report.version)
    return report_view(report)


@router.get("/reports/{id}")
def report_detail(id: UUID, response: Response, actor: Principal, rt: Runtime) -> Payload:
    report = rt.services.publications.report_detail(actor, id)
    etag(response, report.version)
    return report_view(report)


@router.patch("/reports/{id}")
def edit_report(
    id: UUID,
    body: ReportPatch,
    response: Response,
    actor: Principal,
    rt: Runtime,
    if_match: IfMatch = None,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    report = rt.services.publications.revise_report(actor, id, expenses(body), expected(if_match))
    etag(response, report.version)
    return report_view(report)


@router.post("/reports/{id}/publish")
def publish_report(
    id: UUID,
    key: Key,
    response: Response,
    actor: Principal,
    rt: Runtime,
    body: Empty | None = None,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    report = rt.services.publications.publish_report(actor, id, key)
    etag(response, report.version)
    return report_view(report)


@router.post("/reports/{id}/revisions", status_code=201)
def create_revision(
    id: UUID,
    body: RevisionInput,
    response: Response,
    actor: Principal,
    rt: Runtime,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    report = rt.services.publications.create_revision(actor, id, body.reason)
    response.headers["Location"] = f"/v1/reports/{report.id}"
    etag(response, report.version)
    return report_view(report)


@router.get("/houses/{id}/announcements")
def announcements(
    id: UUID,
    request: Request,
    paging: Page,
    actor: Principal,
    rt: Runtime,
    status: AnnouncementStatus | None = None,
) -> Payload:
    records = rt.services.publications.list_announcements(actor, id)
    return paginate(
        [asdict(a) for a in records if status is None or a.status is status],
        paging,
        request,
        actor,
        rt,
    )


@router.post("/houses/{id}/announcements", status_code=201)
def create_announcement(
    id: UUID,
    body: AnnouncementInput,
    response: Response,
    actor: Principal,
    rt: Runtime,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    record = rt.services.publications.create_announcement(actor, id, body.title, body.body)
    response.headers["Location"] = f"/v1/announcements/{record.id}"
    etag(response, record.version)
    return asdict(record)


@router.get("/announcements/{id}")
def announcement_detail(id: UUID, response: Response, actor: Principal, rt: Runtime) -> Payload:
    record = rt.services.publications.announcement_detail(actor, id)
    etag(response, record.version)
    return asdict(record)


@router.patch("/announcements/{id}")
def edit_announcement(
    id: UUID,
    body: AnnouncementInput,
    response: Response,
    actor: Principal,
    rt: Runtime,
    if_match: IfMatch = None,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    record = rt.services.publications.revise_announcement(
        actor, id, body.title, body.body, expected(if_match)
    )
    etag(response, record.version)
    return asdict(record)


@router.post("/announcements/{id}/publish")
def publish_announcement(
    id: UUID,
    key: Key,
    response: Response,
    actor: Principal,
    rt: Runtime,
    body: Empty | None = None,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    record = rt.services.publications.publish_announcement(actor, id, key)
    etag(response, record.version)
    return asdict(record)


@router.post("/announcements/{id}/archive")
def archive_announcement(
    id: UUID,
    response: Response,
    actor: Principal,
    rt: Runtime,
    body: Empty | None = None,
) -> Payload:
    rt.directory.require_role(actor, Role.REPRESENTATIVE)
    record = rt.services.publications.archive_announcement(actor, id)
    etag(response, record.version)
    return asdict(record)
