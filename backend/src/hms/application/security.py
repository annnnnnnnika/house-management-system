from uuid import UUID

from hms.application.ports import AccessStore, Actor
from hms.domain.access import Account, Role, User
from hms.domain.errors import Forbidden, HiddenResource


def active_user(access: AccessStore, actor: Actor) -> User:
    user = access.user(actor.id)
    if user is None or not user.active:
        raise Forbidden("inactive_actor")
    return user


def load_account(access: AccessStore, id: UUID, *, lock: bool = False) -> Account:
    account = access.account(id, lock=lock)
    if account is None or not account.active:
        raise HiddenResource("account_not_found")
    return account


def is_member(access: AccessStore, actor: Actor, account_id: UUID) -> bool:
    return any(
        item.revoked_at is None and item.account_id == account_id
        for item in access.memberships(actor.id)
    )


def require_member(access: AccessStore, actor: Actor, account_id: UUID) -> None:
    active_user(access, actor)
    load_account(access, account_id)
    if not is_member(access, actor, account_id):
        raise HiddenResource("account_not_found")


def require_role(access: AccessStore, actor: Actor, house_id: UUID, role: Role) -> None:
    active_user(access, actor)
    if not access.has_role(actor.id, house_id, role):
        raise HiddenResource("house_not_found")


def require_billing_read(access: AccessStore, actor: Actor, account: Account) -> bool:
    active_user(access, actor)
    specialist = access.has_role(actor.id, account.house_id, Role.SPECIALIST)
    if not specialist and not is_member(access, actor, account.id):
        raise HiddenResource("account_not_found")
    return specialist


def require_publication_read(access: AccessStore, actor: Actor, house_id: UUID) -> bool:
    active_user(access, actor)
    representative = access.has_role(actor.id, house_id, Role.REPRESENTATIVE)
    if not representative and not access.has_house_membership(actor.id, house_id):
        raise HiddenResource("house_not_found")
    return representative
