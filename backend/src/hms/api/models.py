import base64
import hashlib
import hmac
from dataclasses import asdict
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import Query, Request
from pydantic import BaseModel, ConfigDict, Field

from hms.api.errors import FieldProblem
from hms.domain.billing import Charge, ChargeLine
from hms.domain.errors import InvalidInput
from hms.domain.publications import Expense, Report
from hms.domain.values import Money, Period, name_key

type Text150 = Annotated[str, Field(min_length=1, max_length=150)]
type Minor = Annotated[int, Field(strict=True, ge=1, le=99_999_999_999)]
type PeriodText = Annotated[str, Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
type PeriodFilter = Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Input):
    pass


class Credentials(Input):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128, repr=False)


class Registration(Credentials):
    password: str = Field(min_length=12, max_length=128, repr=False)


class InvitationRequest(Input):
    email: str = Field(max_length=254)


class RedeemRequest(Input):
    code: str = Field(min_length=1, max_length=128, repr=False)


class Line(Input):
    name: Text150
    amount_minor: Minor


class ChargePatch(Input):
    lines: list[Line] = Field(max_length=50)


class ChargeDraft(ChargePatch):
    period: PeriodText


class ExpenseInput(Input):
    category: Text150
    explanation: str = Field(max_length=4000)
    amount_minor: Minor


class ReportPatch(Input):
    expenses: list[ExpenseInput] = Field(max_length=100)


class ReportDraft(ReportPatch):
    period: PeriodText


class RevisionInput(Input):
    reason: str = Field(min_length=1, max_length=4000)


class AnnouncementInput(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)


class Pagination(Input):
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=512)


def period(value: str) -> Period:
    return Period(int(value[:4]), int(value[5:]))


def period_text(value: Period) -> str:
    return f"{value.year:04d}-{value.month:02d}"


def lines(body: ChargePatch) -> tuple[ChargeLine, ...]:
    return tuple(
        ChargeLine(uuid4(), line.name.strip(), Money(line.amount_minor)) for line in body.lines
    )


def expenses(body: ReportPatch) -> tuple[Expense, ...]:
    categories: set[str] = set()
    for index, item in enumerate(body.expenses):
        key = name_key(item.category)
        if not key or key in categories:
            raise FieldProblem("invalid_expense_category", f"body.expenses.{index}.category")
        categories.add(key)
    return tuple(
        Expense(uuid4(), item.category.strip(), item.explanation, Money(item.amount_minor))
        for item in body.expenses
    )


def charge_view(
    charge: Charge, *, detail: bool = True, has_pending_payment: bool = False
) -> dict[str, Any]:
    view: dict[str, Any] = {
        "id": charge.id,
        "account_id": charge.account_id,
        "period": period_text(charge.period),
        "status": charge.status,
        "total_minor": charge.total_minor,
        "balance_minor": charge.balance_minor,
        "has_pending_payment": has_pending_payment,
        "version": charge.version,
    }
    if detail:
        view["lines"] = [
            {"id": line.id, "name": line.name, "amount_minor": line.amount.minor}
            for line in charge.lines
        ]
    return view


def report_view(report: Report, *, detail: bool = True) -> dict[str, Any]:
    view = asdict(report)
    view["period"] = period_text(report.period)
    view["total_minor"] = report.total_minor
    del view["expenses"]
    if detail:
        view["expenses"] = [
            {
                "id": item.id,
                "category": item.category,
                "explanation": item.explanation,
                "amount_minor": item.amount.minor,
                "share_basis_points": report.share_basis_points(item),
            }
            for item in report.expenses
        ]
    return view


class Window:
    def __init__(self, spec: Pagination, request: Request, actor_id: UUID, secret: str):
        filters = [
            (k, v) for k, v in request.query_params.multi_items() if k not in {"cursor", "limit"}
        ]
        self.scope = f"{actor_id}:{request.url.path}:{sorted(filters, key=lambda pair: pair[0])}"
        self.secret = secret.encode()
        self.limit = spec.limit
        self.anchor: UUID | None = None
        if spec.cursor is not None:
            try:
                raw = base64.b64decode(spec.cursor, altchars=b"-_", validate=True).decode("ascii")
                anchor, mac = raw.split(".", 1)
                if not hmac.compare_digest(mac, self.signature(anchor)):
                    raise ValueError
                self.anchor = UUID(anchor)
            except (ValueError, UnicodeError):
                raise InvalidInput("invalid_cursor") from None

    def signature(self, anchor: str) -> str:
        return hmac.new(self.secret, f"{self.scope}:{anchor}".encode(), hashlib.sha256).hexdigest()

    def result(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        cursor = None
        if len(rows) > self.limit:
            last = str(rows[self.limit - 1]["id"])
            cursor = base64.urlsafe_b64encode(f"{last}.{self.signature(last)}".encode()).decode(
                "ascii"
            )
        return {"items": rows[: self.limit], "next_cursor": cursor}
