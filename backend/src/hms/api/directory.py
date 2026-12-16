from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from hms.api.models import Window
from hms.application.ports import Actor
from hms.application.security import load_account, require_billing_read, require_publication_read
from hms.domain.access import Role
from hms.domain.billing import PAYMENT_WAIT
from hms.domain.errors import Forbidden, HiddenResource, InvalidInput
from hms.domain.values import Period
from hms.infrastructure.cache import SummaryCache, summary_key
from hms.infrastructure.clock import SystemClock
from hms.infrastructure.store import PgStore

USER = "SELECT id,email FROM app_user WHERE id=:id AND active"
ROLE_ANY = """SELECT 1 FROM staff_grant WHERE user_id=:id AND role=:role
AND revoked_at IS NULL LIMIT 1"""
ACCOUNTS = """
SELECT a.id,a.house_id,a.number,u.number AS unit_number,h.address
FROM membership m JOIN account a ON a.id=m.account_id
JOIN unit u ON u.id=a.unit_id JOIN house h ON h.id=a.house_id
WHERE m.user_id=:id AND m.revoked_at IS NULL AND a.closed_at IS NULL
"""
HOUSES = """
WITH available AS (
    SELECT a.house_id,'resident' AS role FROM membership m JOIN account a ON a.id=m.account_id
    WHERE m.user_id=:id AND m.revoked_at IS NULL AND a.closed_at IS NULL
    UNION
    SELECT house_id,role FROM staff_grant WHERE user_id=:id AND revoked_at IS NULL
)
SELECT h.id,h.address,h.timezone,array_agg(DISTINCT available.role ORDER BY available.role) AS roles
FROM available JOIN house h ON h.id=available.house_id
GROUP BY h.id,h.address,h.timezone
"""
HOUSE_ROLE = """SELECT 1 FROM staff_grant WHERE user_id=:id AND house_id=:house
AND revoked_at IS NULL LIMIT 1"""
HOUSE_ACCOUNTS = """
SELECT a.id,a.house_id,a.number,u.number AS unit_number,h.address
FROM account a JOIN unit u ON u.id=a.unit_id JOIN house h ON h.id=a.house_id
WHERE a.house_id=:house AND a.closed_at IS NULL
AND (CAST(:number AS text) IS NULL OR a.number=:number)
"""
MEMBERSHIPS = """
SELECT u.email,m.id,m.user_id,m.account_id,m.created_at,m.revoked_at
FROM account a JOIN membership m ON m.account_id=a.id
JOIN app_user u ON u.id=m.user_id WHERE a.id=:account
AND a.closed_at IS NULL
"""
ACCOUNT_MANAGER = """
SELECT 1 FROM account a JOIN staff_grant g ON g.house_id=a.house_id
WHERE a.id=:account AND g.user_id=:id AND g.role='representative'
AND g.revoked_at IS NULL AND a.closed_at IS NULL
"""


CHARGES = """
SELECT id,account_id,period,status,total_minor,version,
       CASE WHEN status='paid' THEN 0 ELSE total_minor END AS balance_minor,
       EXISTS (SELECT 1 FROM payment p WHERE p.charge_id=charge.id
               AND p.status='pending' AND p.created_at>:cutoff) AS has_pending_payment
FROM charge WHERE account_id=:parent AND (:staff OR status <> 'draft')
AND (CAST(:period AS date) IS NULL OR period=:period)
"""
PAYMENTS = """
SELECT p.id,p.charge_id,p.amount_minor,p.created_at,
 (:demo AND p.status='pending' AND p.created_at>:cutoff AND p.actor_id=:viewer
  AND EXISTS (SELECT 1 FROM membership m WHERE m.account_id=c.account_id
              AND m.user_id=:viewer AND m.revoked_at IS NULL)) AS can_simulate,
 CASE WHEN p.status='pending' AND p.created_at<=:cutoff THEN 'failed' ELSE p.status END AS status,
 CASE WHEN p.status='pending' AND p.created_at<=:cutoff THEN 'expired' ELSE p.reason END AS reason
FROM payment p JOIN charge c ON c.id=p.charge_id
WHERE c.account_id=:parent AND (CAST(:period AS date) IS NULL OR c.period=:period)
"""
REPORTS = """
SELECT id,house_id,period,revision,version,status,previous_report_id,replacement_reason
FROM report r WHERE house_id=:parent AND (:staff OR status='published')
AND (CAST(:period AS date) IS NULL OR period=:period)
"""
NOTICES = """
SELECT id,house_id,title,body,status,version,published_at,archived_at
FROM announcement WHERE house_id=:parent AND (:staff OR status='published')
"""


def fetch_page(
    conn: Connection,
    window: Window,
    query: str,
    keys: tuple[str, ...],
    *,
    descending: bool = False,
    status: str | None = None,
    **params: object,
) -> dict[str, Any]:
    # Only internal SQL constants supply ordering expressions. Bind every client value.
    direction, op = ("DESC", "<") if descending else ("ASC", ">")
    order = ", ".join(f"{key} {direction}" for key in keys)
    columns = ", ".join(keys)
    if status is not None:
        query = f"SELECT * FROM ({query}) filtered WHERE status=:status"
        params["status"] = str(status)
    sql = f"WITH visible AS NOT MATERIALIZED ({query}) "
    after = ""
    if window.anchor is not None:
        params["anchor"] = window.anchor
        if not conn.scalar(text(sql + "SELECT 1 FROM visible WHERE id=:anchor"), params):
            raise InvalidInput("invalid_cursor")
        after = f"WHERE ({columns}) {op} (SELECT {columns} FROM visible WHERE id=:anchor)"
    sql += f"SELECT * FROM visible {after} ORDER BY {order} LIMIT :size"
    params["size"] = window.limit + 1
    rows = [dict(row) for row in conn.execute(text(sql), params).mappings()]
    for row in rows:
        if "period" in row:
            row["period"] = row["period"].isoformat()[:7]
    return window.result(rows)


class Directory:
    def __init__(
        self, engine: Engine, cache: SummaryCache | None = None, *, demo_enabled: bool = False
    ) -> None:
        self.demo_enabled = demo_enabled
        self.cache = cache
        self.engine = engine

    def user(self, id: UUID) -> dict[str, Any]:
        with self.engine.connect() as conn:
            user = conn.execute(text(USER), {"id": id}).mappings().one_or_none()
            if user is None:
                raise HiddenResource("user_not_found")
            return dict(user)

    def require_role(self, actor: Actor, role: Role) -> None:
        with self.engine.connect() as conn:
            if conn.scalar(text(ROLE_ANY), {"id": actor.id, "role": role.value}) is None:
                raise Forbidden("role_required")

    def snapshot(self) -> Connection:
        return self.engine.connect().execution_options(isolation_level="REPEATABLE READ")

    def my_accounts(self, actor: Actor, page: Window) -> dict[str, Any]:
        with self.snapshot() as conn:
            return fetch_page(conn, page, ACCOUNTS, ("address", "number", "id"), id=actor.id)

    def my_houses(self, actor: Actor, page: Window) -> dict[str, Any]:
        with self.snapshot() as conn:
            return fetch_page(conn, page, HOUSES, ("address", "id"), id=actor.id)

    def house_accounts(
        self, actor: Actor, page: Window, house: UUID, number: str | None
    ) -> dict[str, Any]:
        with self.snapshot() as conn:
            if conn.scalar(text(HOUSE_ROLE), {"id": actor.id, "house": house}) is None:
                raise HiddenResource("house_not_found")
            return fetch_page(
                conn, page, HOUSE_ACCOUNTS, ("number", "id"), house=house, number=number
            )

    def memberships(self, actor: Actor, page: Window, account: UUID) -> dict[str, Any]:
        with self.snapshot() as conn:
            if conn.scalar(text(ACCOUNT_MANAGER), {"id": actor.id, "account": account}) is None:
                raise HiddenResource("account_not_found")
            return fetch_page(conn, page, MEMBERSHIPS, ("id",), account=account)

    def successful_payment(self, charge: UUID) -> UUID:
        with self.engine.connect() as conn:
            query = "SELECT id FROM payment WHERE charge_id=:id AND status='succeeded'"
            return UUID(str(conn.execute(text(query), {"id": charge}).scalar_one()))

    def charges(
        self, actor: Actor, page: Window, account: UUID, period: Period | None, status: str | None
    ) -> dict[str, Any]:
        with self.snapshot() as conn:
            store = PgStore(conn)
            staff = require_billing_read(store, actor, load_account(store, account))
            return fetch_page(
                conn,
                page,
                CHARGES,
                ("period", "id"),
                descending=True,
                parent=account,
                cutoff=SystemClock().now() - PAYMENT_WAIT,
                staff=staff,
                period=as_date(period),
                status=status,
            )

    def payments(
        self, actor: Actor, page: Window, account: UUID, period: Period | None, status: str | None
    ) -> dict[str, Any]:
        with self.snapshot() as conn:
            store = PgStore(conn)
            require_billing_read(store, actor, load_account(store, account))
            return fetch_page(
                conn,
                page,
                PAYMENTS,
                ("created_at", "id"),
                demo=self.demo_enabled,
                viewer=actor.id,
                descending=True,
                parent=account,
                period=as_date(period),
                status=status,
                cutoff=SystemClock().now() - PAYMENT_WAIT,
            )

    def reports(
        self, actor: Actor, page: Window, house: UUID, period: Period | None, status: str | None
    ) -> dict[str, Any]:
        with self.snapshot() as conn:
            staff = require_publication_read(PgStore(conn), actor, house)
            result = fetch_page(
                conn,
                page,
                REPORTS,
                ("period", "revision", "id"),
                descending=True,
                parent=house,
                staff=staff,
                period=as_date(period),
                status=status,
            )

            rows = result["items"]
            keys = {
                r["id"]: summary_key(house, r["period"], r["id"])
                for r in rows
                if r["status"] == "published"
            }
            cached = self.cache.totals(keys) if self.cache else None
            totals = cached or {}
            missing = [r["id"] for r in rows if r["id"] not in totals]
            if missing:
                query = text(
                    "SELECT report_id,sum(amount_minor)::bigint FROM expense "
                    "WHERE report_id=ANY(:ids) GROUP BY report_id"
                )
                totals.update({id: total for id, total in conn.execute(query, {"ids": missing})})
                if self.cache and cached is not None:
                    self.cache.store(
                        {keys[id]: totals[id] for id in missing if id in keys and id in totals}
                    )
            for row in rows:
                row["total_minor"] = totals.get(row["id"], 0)
            return result

    def announcements(
        self, actor: Actor, page: Window, house: UUID, status: str | None
    ) -> dict[str, Any]:
        with self.snapshot() as conn:
            staff = require_publication_read(PgStore(conn), actor, house)
            return fetch_page(
                conn,
                page,
                NOTICES,
                ("COALESCE(published_at, '-infinity')" if staff else "published_at", "id"),
                descending=True,
                parent=house,
                staff=staff,
                status=status,
            )


def as_date(period: Period | None) -> date | None:
    return date(period.year, period.month, 1) if period else None
