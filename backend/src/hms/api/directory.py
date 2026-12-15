from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from hms.application.ports import Actor
from hms.domain.access import Role
from hms.domain.errors import Forbidden, HiddenResource

USER = "SELECT id,email FROM app_user WHERE id=:id AND active"
ROLE_ANY = """SELECT 1 FROM staff_grant WHERE user_id=:id AND role=:role
AND revoked_at IS NULL LIMIT 1"""
ACCOUNTS = """
SELECT a.id,a.house_id,a.number,u.number AS unit_number,h.address
FROM membership m JOIN account a ON a.id=m.account_id
JOIN unit u ON u.id=a.unit_id JOIN house h ON h.id=a.house_id
WHERE m.user_id=:id AND m.revoked_at IS NULL AND a.closed_at IS NULL
ORDER BY h.address,a.number,a.id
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
GROUP BY h.id,h.address,h.timezone ORDER BY h.address,h.id
"""
HOUSE_ROLE = """SELECT 1 FROM staff_grant WHERE user_id=:id AND house_id=:house
AND revoked_at IS NULL LIMIT 1"""
HOUSE_ACCOUNTS = """
SELECT a.id,a.house_id,a.number,u.number AS unit_number,h.address
FROM account a JOIN unit u ON u.id=a.unit_id JOIN house h ON h.id=a.house_id
WHERE a.house_id=:house AND a.closed_at IS NULL
AND (CAST(:number AS text) IS NULL OR a.number=:number)
ORDER BY a.number,a.id
"""
MEMBERSHIPS = """
SELECT m.id,m.user_id,m.account_id,m.created_at,m.revoked_at
FROM account a JOIN membership m ON m.account_id=a.id WHERE a.id=:account
AND a.closed_at IS NULL ORDER BY m.id
"""
ACCOUNT_MANAGER = """
SELECT 1 FROM account a JOIN staff_grant g ON g.house_id=a.house_id
WHERE a.id=:account AND g.user_id=:id AND g.role='representative'
AND g.revoked_at IS NULL AND a.closed_at IS NULL
"""


class Directory:
    def __init__(self, engine: Engine) -> None:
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

    def my_accounts(self, actor: Actor) -> list[dict[str, Any]]:
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(text(ACCOUNTS), {"id": actor.id}).mappings()]

    def my_houses(self, actor: Actor) -> list[dict[str, Any]]:
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(text(HOUSES), {"id": actor.id}).mappings()]

    def house_accounts(self, actor: Actor, house: UUID, number: str | None) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            if conn.scalar(text(HOUSE_ROLE), {"id": actor.id, "house": house}) is None:
                raise HiddenResource("house_not_found")
            return [
                dict(row)
                for row in conn.execute(
                    text(HOUSE_ACCOUNTS), {"house": house, "number": number}
                ).mappings()
            ]

    def memberships(self, actor: Actor, account: UUID) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            if conn.scalar(text(ACCOUNT_MANAGER), {"id": actor.id, "account": account}) is None:
                raise HiddenResource("account_not_found")
            return [
                dict(row)
                for row in conn.execute(text(MEMBERSHIPS), {"account": account}).mappings()
            ]
