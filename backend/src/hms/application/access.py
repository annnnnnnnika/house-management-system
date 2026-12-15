import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

from hms.application.ports import Actor, Audit, Clock, IdFactory, PasswordHasher, UnitOfWork
from hms.application.security import active_user, load_account, require_role
from hms.domain.access import Invitation, Membership, Role, User, normalize_email
from hms.domain.errors import Conflict, HiddenResource, InvalidInput

INVITATION_TTL = timedelta(hours=24)
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
MAX_INVITATION_CODE_LENGTH = 128


def create_code() -> str:
    return token_urlsafe(32)


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class IssuedInvitation:
    id: UUID
    code: str = field(repr=False)


class AccessService:
    def __init__(
        self,
        uow: UnitOfWork,
        clock: Clock,
        passwords: PasswordHasher,
        ids: IdFactory = uuid4,
        codes: Callable[[], str] = create_code,
    ) -> None:
        self.uow = uow
        self.clock = clock
        self.passwords = passwords
        self.ids = ids
        self.codes = codes

    def register(self, email: str, password: str) -> UUID:
        email = normalize_email(email)
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            raise InvalidInput("invalid_password_length")
        with self.uow.transaction() as work:
            if work.access.user_by_email(email) is not None:
                raise Conflict("email_already_registered")
            user = User(self.ids(), email, self.passwords.hash(password))
            work.access.save_user(user)
        return user.id

    def issue_invitation(self, actor: Actor, account_id: UUID, email: str) -> IssuedInvitation:
        email = normalize_email(email)
        with self.uow.transaction() as work:
            account = load_account(work.access, account_id, lock=True)
            require_role(work.access, actor, account.house_id, Role.REPRESENTATIVE)
            now = self.clock.now()
            previous = work.access.unused_invitation(account_id, email)
            if previous is not None:
                work.access.save_invitation(previous.revoke(now))
            code = self.codes()
            invitation = Invitation(
                self.ids(), account_id, email, code_hash(code), now + INVITATION_TTL
            )
            work.access.save_invitation(invitation)
            work.journal.audit(
                Audit(actor.id, "invitation_issued", invitation.id, now, actor.request_id)
            )
        return IssuedInvitation(invitation.id, code)

    def redeem_invitation(self, actor: Actor, code: str) -> Membership:
        if not 1 <= len(code) <= MAX_INVITATION_CODE_LENGTH:
            raise InvalidInput("invalid_invitation")
        token_hash = code_hash(code)
        with self.uow.transaction() as work:
            work.access.lock_user(actor.id)
            user = active_user(work.access, actor)
            invitation = work.access.invitation_by_hash(token_hash)
            if invitation is None:
                raise InvalidInput("invalid_invitation")
            try:
                load_account(work.access, invitation.account_id, lock=True)
            except HiddenResource:
                raise InvalidInput("invalid_invitation") from None
            # Reload under the same account lock used by reissue.
            invitation = work.access.invitation_by_hash(token_hash)
            if invitation is None:
                raise InvalidInput("invalid_invitation")
            now = self.clock.now()
            redeemed = invitation.redeem(user.email, now)
            current = next(
                (
                    m
                    for m in work.access.memberships(user.id)
                    if m.account_id == invitation.account_id and m.revoked_at is None
                ),
                None,
            )
            membership = current or Membership(self.ids(), user.id, invitation.account_id, now)
            work.access.save_invitation(redeemed)
            if current is None:
                work.access.save_membership(membership)
            work.journal.audit(
                Audit(actor.id, "invitation_redeemed", invitation.id, now, actor.request_id)
            )
        return membership

    def revoke_membership(
        self, actor: Actor, membership_id: UUID, *, confirm_last: bool = False
    ) -> Membership:
        with self.uow.transaction() as work:
            membership = work.access.membership(membership_id)
            if membership is None:
                raise HiddenResource("membership_not_found")
            work.access.lock_user(membership.user_id)
            account = load_account(work.access, membership.account_id, lock=True)
            require_role(work.access, actor, account.house_id, Role.REPRESENTATIVE)
            current = work.access.membership(membership_id)
            if current is None:
                raise HiddenResource("membership_not_found")
            if current.revoked_at is not None:
                return current
            count = sum(
                m.revoked_at is None
                for m in work.access.memberships(current.user_id)
                if (linked := work.access.account(m.account_id)) is not None and linked.active
            )
            if count == 1 and not confirm_last:
                raise Conflict("confirm_last_membership")
            now = self.clock.now()
            revoked = current.revoke(now)
            work.access.save_membership(revoked)
            work.journal.audit(
                Audit(actor.id, "membership_revoked", revoked.id, now, actor.request_id)
            )
            return revoked
