from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from hms.domain.errors import InvalidInput

EMAIL = re.compile(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", re.ASCII)


def normalize_email(value: str) -> str:
    address = value.strip().casefold()
    if len(address) > 254 or not EMAIL.fullmatch(address):
        raise InvalidInput("invalid_email")
    return address


class Role(StrEnum):
    REPRESENTATIVE = "representative"
    SPECIALIST = "specialist"


@dataclass(frozen=True, slots=True)
class User:
    id: UUID
    email: str
    password_hash: str
    active: bool = True


@dataclass(frozen=True, slots=True)
class Organization:
    id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class House:
    id: UUID
    organization_id: UUID
    timezone: str = "Asia/Omsk"


@dataclass(frozen=True, slots=True)
class Unit:
    id: UUID
    house_id: UUID
    number: str


@dataclass(frozen=True, slots=True)
class Account:
    id: UUID
    house_id: UUID
    unit_id: UUID
    number: str
    active: bool = True


@dataclass(frozen=True, slots=True)
class StaffGrant:
    user_id: UUID
    house_id: UUID
    role: Role
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Membership:
    id: UUID
    user_id: UUID
    account_id: UUID
    created_at: datetime
    revoked_at: datetime | None = None

    def revoke(self, now: datetime) -> Membership:
        return replace(self, revoked_at=now) if self.revoked_at is None else self


@dataclass(frozen=True, slots=True)
class Invitation:
    id: UUID
    account_id: UUID
    email: str
    token_hash: str
    expires_at: datetime
    used_at: datetime | None = None
    revoked_at: datetime | None = None

    def redeem(self, email: str, now: datetime) -> Invitation:
        if (
            email != self.email
            or now >= self.expires_at
            or self.used_at is not None
            or self.revoked_at is not None
        ):
            raise InvalidInput("invalid_invitation")
        return replace(self, used_at=now)

    def revoke(self, now: datetime) -> Invitation:
        return replace(self, revoked_at=now)
