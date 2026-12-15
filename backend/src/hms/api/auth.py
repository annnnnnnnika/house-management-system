import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

import jwt
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine, RowMapping

from hms.domain.access import normalize_email
from hms.domain.errors import DomainError
from hms.infrastructure.credentials import ArgonPasswords

ACCESS_SECONDS = 900
REFRESH_SECONDS = 604_800
LIMIT_SECONDS = 600
MAX_FAILURES = 5
ISSUER = "hms"
AUDIENCE = "hms-web"
COOKIE = "hms_refresh"

USER_LOGIN = "SELECT id, active, password_hash FROM app_user WHERE email = :email"
USER_ACTIVE = "SELECT active FROM app_user WHERE id = :id"
LOCK = "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"
LIMIT = "SELECT started_at, failures FROM login_limit WHERE scope = :scope"
COUNT = """
INSERT INTO login_limit(scope,started_at,failures) VALUES (:scope,:start,:failures)
ON CONFLICT(scope) DO UPDATE SET started_at=EXCLUDED.started_at,failures=EXCLUDED.failures
"""
RESET = "DELETE FROM login_limit WHERE scope = :scope"
SESSION = "SELECT * FROM session WHERE refresh_hash = :hash"
INSERT = """
INSERT INTO session(id,user_id,family_id,refresh_hash,created_at,expires_at)
VALUES (:id,:user_id,:family,:hash,:now,:expires)
"""
REPLACED = "UPDATE session SET replaced_at=:now WHERE id=:id"
REVOKE = "UPDATE session SET revoked_at=:now WHERE family_id=:family AND revoked_at IS NULL"


class Unauthorized(DomainError):
    pass


class Throttled(DomainError):
    def __init__(self, seconds: int) -> None:
        super().__init__("rate_limited")
        self.seconds = seconds


def now_utc() -> datetime:
    return datetime.now(UTC)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Tokens:
    access: str
    refresh: str
    max_age: int


class Auth:
    def __init__(
        self,
        engine: Engine,
        secret: str,
        passwords: ArgonPasswords,
        clock: Callable[[], datetime] = now_utc,
    ) -> None:
        self.engine = engine
        self.secret = secret
        self.passwords = passwords
        self.clock = clock
        self.dummy = passwords.hash(token_urlsafe(32))

    def verify_access(self, encoded: str) -> UUID:
        try:
            if jwt.get_unverified_header(encoded).get("typ") != "at+jwt":
                raise ValueError
            claims = jwt.decode(
                encoded,
                self.secret,
                algorithms=["HS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["exp", "sub", "iat", "jti", "iss", "aud"]},
            )
            user_id = UUID(claims["sub"])
        except (jwt.PyJWTError, ValueError, TypeError):
            raise Unauthorized("invalid_access_token") from None
        with self.engine.connect() as conn:
            active = conn.scalar(text(USER_ACTIVE), {"id": user_id})
        if not active:
            raise Unauthorized("invalid_access_token")
        return user_id

    def authenticate(self, email: str, password: str, peer: str) -> Tokens:
        normalized = normalize_email(email)
        scope = digest(f"login:{peer}:{normalized}")
        tokens = None
        with self.engine.begin() as conn:
            now = self.clock()
            failures, start = self._rate_state(conn, scope, now)
            user = conn.execute(text(USER_LOGIN), {"email": normalized}).mappings().one_or_none()
            valid = self.passwords.verify(user.password_hash if user else self.dummy, password)
            if user and user.active and valid:
                conn.execute(text(RESET), {"scope": scope})
                tokens = self._issue(
                    conn, user.id, uuid4(), now, now + timedelta(seconds=REFRESH_SECONDS)
                )
            else:
                self._count_failure(conn, scope, start, failures)
        if tokens is None:
            raise Unauthorized("invalid_credentials")
        return tokens

    @staticmethod
    def _count_failure(conn: Connection, scope: str, start: datetime, failures: int) -> None:
        conn.execute(text(COUNT), {"scope": scope, "start": start, "failures": failures + 1})

    @staticmethod
    def _rate_state(conn: Connection, scope: str, now: datetime) -> tuple[int, datetime]:
        conn.execute(text(LOCK), {"key": scope})
        row = conn.execute(text(LIMIT), {"scope": scope}).mappings().one_or_none()
        if row is None:
            return 0, now
        elapsed = (now - row.started_at).total_seconds()
        if elapsed >= LIMIT_SECONDS:
            return 0, now
        if row.failures >= MAX_FAILURES:
            raise Throttled(max(1, LIMIT_SECONDS - int(elapsed)))
        return int(row.failures), row.started_at

    def guard_invitation[T](
        self, actor_id: UUID, peer: str, redeem: Callable[[Connection], T]
    ) -> T:
        scope = digest(f"redeem:{peer}:{actor_id}")
        failure: DomainError | None = None
        with self.engine.begin() as conn:
            failures, start = self._rate_state(conn, scope, self.clock())
            try:
                result = redeem(conn)
            except DomainError as exc:
                if exc.code != "invalid_invitation":
                    raise
                failure = exc
                self._count_failure(conn, scope, start, failures)
            else:
                conn.execute(text(RESET), {"scope": scope})
        if failure is not None:
            raise failure
        return result

    def refresh(self, token: str) -> Tokens:
        tokens = None
        with self.engine.begin() as conn:
            row = self._get_session(conn, token)
            if row:
                now = self.clock()
                if row.replaced_at is not None and row.expires_at > now:
                    conn.execute(text(REVOKE), {"now": now, "family": row.family_id})
                elif (
                    row.revoked_at is None
                    and row.expires_at > now
                    and conn.scalar(text(USER_ACTIVE), {"id": row.user_id})
                ):
                    conn.execute(text(REPLACED), {"id": row.id, "now": now})
                    tokens = self._issue(conn, row.user_id, row.family_id, now, row.expires_at)
        if tokens is None:
            raise Unauthorized("invalid_refresh_token")
        return tokens

    def logout(self, token: str) -> None:
        with self.engine.begin() as conn:
            row = self._get_session(conn, token)
            if row:
                conn.execute(text(REVOKE), {"now": self.clock(), "family": row.family_id})

    @staticmethod
    def _get_session(conn: Connection, token: str) -> "RowMapping | None":
        if not 1 <= len(token) <= 128:
            return None
        params = {"hash": digest(token)}
        row = conn.execute(text(SESSION), params).mappings().one_or_none()
        if row is not None:
            conn.execute(text(LOCK), {"key": f"session:{row.family_id}"})
            row = conn.execute(text(SESSION), params).mappings().one_or_none()
        return row

    def _issue(
        self, conn: Connection, user_id: UUID, family: UUID, now: datetime, expires: datetime
    ) -> Tokens:
        opaque = token_urlsafe(48)
        conn.execute(
            text(INSERT),
            {
                "id": uuid4(),
                "user_id": user_id,
                "family": family,
                "hash": digest(opaque),
                "now": now,
                "expires": expires,
            },
        )
        access = jwt.encode(
            {
                "sub": str(user_id),
                "iss": ISSUER,
                "aud": AUDIENCE,
                "iat": now,
                "exp": now + timedelta(seconds=ACCESS_SECONDS),
                "jti": str(uuid4()),
            },
            self.secret,
            algorithm="HS256",
            headers={"typ": "at+jwt"},
        )
        return Tokens(access, opaque, max(0, int((expires - now).total_seconds())))
