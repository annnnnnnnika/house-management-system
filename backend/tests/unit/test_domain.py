from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from hms.api.dependencies import Services, compose_services
from hms.application.ports import Actor, Event
from hms.domain.access import Account, Membership, Role, StaffGrant, User
from hms.domain.billing import Charge, ChargeLine, ChargeStatus, PaymentOutcome, PaymentStatus
from hms.domain.errors import Conflict, Forbidden, HiddenResource, InvalidInput
from hms.domain.publications import AnnouncementStatus, Expense, ReportStatus
from hms.domain.values import Money, Period
from tests.doubles import ManualClock, MemoryStore, MemoryUnit, TestPasswordHasher

PERIOD = Period(2025, 1)


@dataclass
class Building:
    uow: MemoryUnit
    clock: ManualClock
    services: Services
    house: UUID
    account: UUID
    neighbor_house: UUID
    neighbor_account: UUID
    resident: Actor
    co_resident: Actor
    neighbor: Actor
    representative: Actor
    specialist: Actor


@pytest.fixture
def building() -> Building:
    uow = MemoryUnit()
    clock = ManualClock(datetime(2025, 1, 1, tzinfo=UTC))
    services = compose_services(uow, TestPasswordHasher(), demo_enabled=True, clock=clock)
    house, account, neighbor_house, neighbor_account = (uuid4() for _ in range(4))
    resident, co_resident, neighbor, representative, specialist = (Actor(uuid4()) for _ in range(5))
    for index, actor in enumerate((resident, co_resident, neighbor, representative, specialist)):
        uow.state.save_user(User(actor.id, f"user{index}@example.invalid", "test-only-hash"))
    uow.state.accounts[account] = Account(account, house, uuid4(), "01")
    uow.state.accounts[neighbor_account] = Account(neighbor_account, neighbor_house, uuid4(), "02")
    for actor, account_id in (
        (resident, account),
        (co_resident, account),
        (neighbor, neighbor_account),
    ):
        uow.state.save_membership(Membership(uuid4(), actor.id, account_id, clock.now()))
    uow.state.grants.extend(
        [
            StaffGrant(representative.id, house, Role.REPRESENTATIVE),
            StaffGrant(specialist.id, house, Role.SPECIALIST),
        ]
    )
    return Building(
        uow,
        clock,
        services,
        house,
        account,
        neighbor_house,
        neighbor_account,
        resident,
        co_resident,
        neighbor,
        representative,
        specialist,
    )


def line(name: str = "Отопление", minor: int = 125_000) -> ChargeLine:
    return ChargeLine(uuid4(), name, Money(minor))


def expense(name: str = "Уборка", minor: int = 50_000) -> Expense:
    return Expense(uuid4(), name, "Подъезд", Money(minor))


def published_charge(b: Building, period: Period = PERIOD, key: str = "publish") -> Charge:
    billing = b.services.billing
    charge = billing.create_charge(
        b.specialist, b.account, period, (line(), line("Содержание жилья", 35_050))
    )
    return billing.publish_charge(b.specialist, charge.id, key, charge.version)


@pytest.mark.parametrize("value", [0, -1, 100_000_000_000], ids=["zero", "negative", "above-limit"])
def test_money_rejects_outside_positive_range(value: int) -> None:
    with pytest.raises(InvalidInput, match="amount_out_of_range"):
        Money(value)


def test_period_rejects_invalid_month() -> None:
    with pytest.raises(InvalidInput, match="invalid_period"):
        Period(2025, 13)


@pytest.mark.parametrize("length", [11, 129], ids=["under-minimum", "over-maximum"])
def test_registration_rejects_password_length(building: Building, length: int) -> None:
    with pytest.raises(InvalidInput, match="invalid_password_length"):
        building.services.access.register("new@example.invalid", "x" * length)


def test_registration_normalizes_email_without_granting_rights(building: Building) -> None:
    svc = building.services.access
    actor = Actor(svc.register(" NEW@example.invalid ", "x" * 12))

    with pytest.raises(Conflict, match="email_already_registered"):
        svc.register("new@example.invalid", "x" * 128)
    with pytest.raises(HiddenResource):
        building.services.billing.list_charges(actor, building.account)
    assert building.uow.state.users[actor.id].password_hash == "test-only-hash"


def test_reissuing_and_redeeming_invitation_never_exposes_clear_code_in_storage(
    building: Building,
) -> None:
    b = building
    service = b.services.access
    user = Actor(service.register("new@example.invalid", "x" * 128))
    old = service.issue_invitation(b.representative, b.account, "new@example.invalid")
    current = service.issue_invitation(b.representative, b.account, "new@example.invalid")

    for actor, code in ((user, old.code), (b.neighbor, current.code), (user, "missing")):
        with pytest.raises(InvalidInput, match="^invalid_invitation$"):
            service.redeem_invitation(actor, code)
    membership = service.redeem_invitation(user, current.code)
    with pytest.raises(InvalidInput, match="^invalid_invitation$"):
        service.redeem_invitation(user, current.code)

    assert membership.account_id == b.account
    assert b.uow.state.invites[current.id].used_at == b.clock.now()
    assert current.code not in repr(b.uow.state)
    assert building.services.billing.list_charges(user, building.account) == ()


@pytest.mark.parametrize(("seconds", "allowed"), [(86399, True), (86400, False), (86401, False)])
def test_invitation_expiry_is_exclusive(building: Building, seconds: int, allowed: bool) -> None:
    b = building
    service = b.services.access
    invitation = service.issue_invitation(b.representative, b.account, "user2@example.invalid")
    b.clock.current += timedelta(seconds=seconds)

    if allowed:
        membership = service.redeem_invitation(b.neighbor, invitation.code)
        assert membership.account_id == b.account
        assert b.uow.state.invites[invitation.id].used_at == b.clock.now()
    else:
        with pytest.raises(InvalidInput, match="^invalid_invitation$"):
            service.redeem_invitation(b.neighbor, invitation.code)
        assert b.uow.state.invites[invitation.id].used_at is None


def test_revoking_last_membership_needs_confirmation_and_invalidates_reads(
    building: Building,
) -> None:
    b = building
    charge = published_charge(b)
    service = b.services.access
    link = b.uow.state.memberships(b.resident.id)[0]

    with pytest.raises(Conflict, match="confirm_last_membership"):
        service.revoke_membership(b.representative, link.id)
    service.revoke_membership(b.representative, link.id, confirm_last=True)
    service.revoke_membership(b.representative, link.id, confirm_last=True)

    with pytest.raises(HiddenResource):
        b.services.billing.charge_detail(b.resident, charge.id)
    assert b.services.billing.charge_detail(b.co_resident, charge.id) == charge
    assert [a.action for a in b.uow.state.audits].count("membership_revoked") == 1


def test_charge_checks_scope_duplicate_period_and_immutable_lines(building: Building) -> None:
    b = building
    service = b.services.billing
    draft = service.create_charge(b.specialist, b.account, PERIOD, ())
    assert service.list_charges(b.resident, b.account) == ()
    with pytest.raises(HiddenResource):
        service.charge_detail(b.resident, draft.id)
    with pytest.raises(HiddenResource):
        service.create_charge(b.specialist, b.neighbor_account, PERIOD, (line(),))
    with pytest.raises(Conflict, match="charge_period_exists"):
        service.create_charge(b.specialist, b.account, PERIOD, (line(),))
    with pytest.raises(InvalidInput, match="charge_lines_required"):
        service.publish_charge(b.specialist, draft.id, "publish", draft.version)
    revised = service.revise_charge(b.specialist, draft.id, (line(),), draft.version)
    with pytest.raises(Conflict, match="stale_version"):
        service.revise_charge(b.specialist, draft.id, (line(),), draft.version)

    published = service.publish_charge(b.specialist, revised.id, "publish", revised.version)
    assert service.publish_charge(b.specialist, revised.id, "publish", revised.version) == published
    with pytest.raises(Conflict, match="charge_not_draft"):
        service.revise_charge(b.specialist, revised.id, (), revised.version)
    assert service.list_charges(b.resident, b.account, PERIOD) == (published,)


def test_charge_lines_enforce_normalized_names_and_limits(building: Building) -> None:
    b = building
    service = b.services.billing
    with pytest.raises(InvalidInput, match="invalid_charge_lines"):
        service.create_charge(b.specialist, b.account, PERIOD, (line(), line("  ОТОПЛЕНИЕ  ")))
    with pytest.raises(InvalidInput, match="invalid_charge_lines"):
        service.create_charge(
            b.specialist, b.account, PERIOD, tuple(line(str(i)) for i in range(51))
        )
    created = service.create_charge(
        b.specialist, b.account, PERIOD, tuple(line(str(i), 1) for i in range(50))
    )
    assert (
        service.publish_charge(b.specialist, created.id, "publish", created.version).total_minor
        == 50
    )


def test_single_payment_succeeds_when_household_confirms_in_parallel(building: Building) -> None:
    b = building
    charge = published_charge(b)
    billing = b.services.billing

    def attempt(actor: Actor) -> UUID | None:
        try:
            return billing.start_payment(actor, charge.id, "try-1").id
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, (b.resident, b.co_resident)))

    assert sum(value is not None for value in results) == 1
    winner = b.resident if results[0] is not None else b.co_resident
    other = b.co_resident if winner == b.resident else b.resident
    replayed = billing.start_payment(winner, charge.id, "try-1")
    production = compose_services(b.uow, TestPasswordHasher(), clock=b.clock)
    assert not production.billing.payment_detail(winner, replayed.id).can_simulate
    assert replayed.can_simulate
    assert billing.history(winner, b.account)[0].can_simulate
    assert not billing.history(other, b.account)[0].can_simulate
    assert replayed.id in results
    assert replayed.amount_minor == 160_050
    with pytest.raises(HiddenResource):
        billing.simulate(other, replayed.id, PaymentOutcome.SUCCEEDED)

    result = billing.simulate(winner, replayed.id, PaymentOutcome.SUCCEEDED)
    assert billing.simulate(winner, replayed.id, PaymentOutcome.SUCCEEDED) == result
    assert billing.history(other, b.account, PERIOD) == (result,)
    with pytest.raises(Conflict, match="charge_not_payable"):
        billing.start_payment(other, charge.id, "second-key")
    with pytest.raises(Conflict, match="payment_outcome_conflict"):
        billing.simulate(winner, result.id, PaymentOutcome.FAILED)
    assert billing.charge_detail(b.specialist, charge.id).balance_minor == 0
    assert billing.payment_detail(b.resident, result.id).status is PaymentStatus.SUCCEEDED
    assert [e.kind for e in b.uow.state.events] == ["PaymentSucceeded"]


def test_decline_and_expiry_keep_balance_and_allow_new_attempt(building: Building) -> None:
    b = building
    charge = published_charge(b)
    billing = b.services.billing
    first = billing.start_payment(b.resident, charge.id, "first")
    failed = billing.simulate(b.resident, first.id, PaymentOutcome.FAILED)

    assert failed.reason == "declined"
    assert billing.charge_detail(b.specialist, charge.id).balance_minor == charge.total_minor
    second = billing.start_payment(b.resident, charge.id, "second")
    b.clock.current += timedelta(minutes=15) - timedelta(microseconds=1)
    assert billing.payment_detail(b.resident, second.id).status is PaymentStatus.PENDING
    assert billing.charge_state(b.resident, charge.id)[1]
    b.clock.current += timedelta(microseconds=1)
    assert not billing.charge_state(b.resident, charge.id)[1]
    assert billing.payment_detail(b.resident, second.id).reason == "expired"
    assert billing.history(b.resident, b.account, status=PaymentStatus.PENDING) == ()
    assert len(billing.history(b.resident, b.account, status=PaymentStatus.FAILED)) == 2
    third = billing.start_payment(b.resident, charge.id, "third")

    assert len({first.id, second.id, third.id}) == 3
    assert billing.payment_detail(b.resident, second.id).reason == "expired"
    assert billing.expire_payment(third.id).status is PaymentStatus.PENDING
    assert [row.kind for row in b.uow.state.events] == ["PaymentFailed", "PaymentFailed"]


def test_expiring_before_resolution_persists_failed_result(building: Building) -> None:
    b = building
    charge = published_charge(b)
    attempt = b.services.billing.start_payment(b.resident, charge.id, "start")
    b.clock.current += timedelta(minutes=15)

    billing = b.services.billing
    for _ in range(2):
        with pytest.raises(Conflict, match="payment_outcome_conflict"):
            billing.simulate(b.resident, attempt.id, PaymentOutcome.SUCCEEDED)
    result = billing.simulate(b.resident, attempt.id, PaymentOutcome.FAILED)
    assert result.reason == "expired"
    assert [event.kind for event in b.uow.state.events] == ["PaymentFailed"]
    assert b.services.billing.charge_detail(b.resident, charge.id).status is ChargeStatus.PUBLISHED
    assert b.services.billing.expire_payment(attempt.id) == result


def test_idempotency_key_cannot_be_reused_for_another_charge(building: Building) -> None:
    b = building
    first = published_charge(b)
    second = published_charge(b, Period(2025, 2), "publish-2")
    b.services.billing.start_payment(b.resident, first.id, "same")
    with pytest.raises(InvalidInput, match="idempotency_key_reused"):
        b.services.billing.start_payment(b.resident, second.id, "same")
    b.clock.current += timedelta(hours=24)
    assert b.services.billing.start_payment(b.resident, second.id, "same").charge_id == second.id


def test_staff_role_and_demo_gate_are_checked_before_writes(building: Building) -> None:
    b = building
    charge = published_charge(b)
    production = compose_services(b.uow, TestPasswordHasher(), clock=b.clock)
    with pytest.raises(HiddenResource):
        production.billing.start_payment(b.resident, charge.id, "disabled")
    with pytest.raises(HiddenResource):
        b.services.billing.start_payment(b.neighbor, charge.id, "inaccessible")
    with pytest.raises(Forbidden):
        b.services.billing.charge_detail(Actor(uuid4()), charge.id)
    assert b.uow.state.payments_by_id == {}


def test_only_current_report_is_visible_and_competing_revision_is_rejected(
    building: Building,
) -> None:
    b = building
    service = b.services.publications
    draft = service.create_report(b.representative, b.house, PERIOD, (expense(),))
    with pytest.raises(HiddenResource):
        service.report_detail(b.resident, draft.id)
    published = service.publish_report(b.representative, draft.id, "first", draft.version)
    with pytest.raises(HiddenResource):
        service.list_reports(b.neighbor, b.house, PERIOD)
    with pytest.raises(Conflict, match="^report_not_draft$"):
        service.revise_report(b.representative, published.id, (), published.version)
    v2 = service.create_revision(b.representative, published.id, "Уточнить сумму")
    v3 = service.create_revision(b.representative, published.id, "Уточнить пояснение")
    assert v2.expenses[0].id != published.expenses[0].id
    assert v2.expenses[0].id != v3.expenses[0].id

    revised = service.revise_report(b.representative, v2.id, (expense(minor=75_000),), v2.version)
    active = service.publish_report(b.representative, revised.id, "activate", revised.version)
    with pytest.raises(Conflict, match="report_predecessor_changed"):
        service.publish_report(b.representative, v3.id, "rival", v3.version)

    assert (
        service.publish_report(b.representative, revised.id, "activate", revised.version) == active
    )
    assert service.list_reports(b.resident, b.house, PERIOD) == (active,)
    assert service.report_detail(b.representative, published.id).status is ReportStatus.SUPERSEDED
    with pytest.raises(HiddenResource):
        service.report_detail(b.resident, published.id)
    assert len(b.uow.state.events) == 2


def test_report_preserves_exact_total_and_limits_publishing(building: Building) -> None:
    b = building
    service = b.services.publications
    with pytest.raises(HiddenResource):
        service.create_report(b.specialist, b.house, PERIOD, ())
    with pytest.raises(InvalidInput, match="invalid_expense_categories"):
        service.create_report(b.representative, b.house, PERIOD, (expense(), expense(" УБОРКА ")))

    empty = service.create_report(b.representative, b.house, PERIOD, ())
    with pytest.raises(InvalidInput, match="expenses_required"):
        service.publish_report(b.representative, empty.id, "empty", empty.version)
    items = (expense(minor=100), expense("Охрана", 200))
    revised = service.revise_report(b.representative, empty.id, items, empty.version)
    published = service.publish_report(b.representative, revised.id, "filled", revised.version)
    assert published.total_minor == 300
    assert published.share_basis_points(items[0]) == 3333
    assert published.share_basis_points(items[1]) == 6667


def test_archived_announcement_is_hidden_and_repeat_does_not_duplicate_audit(
    building: Building,
) -> None:
    b = building
    service = b.services.publications
    draft = service.create_announcement(b.representative, b.house, "  Работы ", "<b>Текст</b>")
    with pytest.raises(HiddenResource):
        service.announcement_detail(b.resident, draft.id)
    edited = service.revise_announcement(b.representative, draft.id, "Работы", draft.body, 1)
    published = service.publish_announcement(
        b.representative, draft.id, "publication", edited.version
    )
    assert published.version == edited.version + 1
    assert published.body == "<b>Текст</b>"
    assert service.list_announcements(b.resident, b.house) == (published,)
    with pytest.raises(HiddenResource):
        service.list_announcements(b.neighbor, b.house)

    archived = service.archive_announcement(b.representative, draft.id)
    assert service.archive_announcement(b.representative, draft.id) == archived
    assert archived.status is AnnouncementStatus.ARCHIVED
    assert service.list_announcements(b.resident, b.house) == ()
    assert [x.action for x in b.uow.state.audits] == [
        "announcement_published",
        "announcement_archived",
    ]


def test_outbox_failure_rolls_back_payment_and_charge(
    building: Building, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = building
    billing = b.services.billing
    charge = published_charge(b)
    attempt = billing.start_payment(b.resident, charge.id, "start")

    def unavailable(store: MemoryStore, event: Event) -> None:
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(MemoryStore, "event", unavailable)
    with pytest.raises(RuntimeError, match="outbox unavailable"):
        billing.simulate(b.resident, attempt.id, PaymentOutcome.SUCCEEDED)

    assert billing.payment_detail(b.resident, attempt.id).status is PaymentStatus.PENDING
    assert billing.charge_detail(b.resident, charge.id).balance_minor == charge.total_minor
    assert b.uow.state.events == []


@pytest.mark.parametrize(
    ("role", "state", "operation", "visible"),
    [
        ("resident", "draft", "list", False),
        ("resident", "published", "detail", True),
        ("resident", "paid", "list", True),
        ("co_resident", "draft", "detail", False),
        ("co_resident", "published", "list", True),
        ("co_resident", "paid", "detail", True),
        ("neighbor", "draft", "list", False),
        ("neighbor", "published", "detail", False),
        ("neighbor", "paid", "list", False),
        ("specialist", "draft", "detail", True),
        ("specialist", "published", "list", True),
        ("specialist", "paid", "detail", True),
    ],
)
def test_charge_visibility_pairwise(
    building: Building,
    role: str,
    state: str,
    operation: str,
    visible: bool,
) -> None:
    service = building.services.billing
    actor: Actor = getattr(building, role)
    charge = service.create_charge(building.specialist, building.account, PERIOD, (line(),))
    if state != "draft":
        charge = service.publish_charge(building.specialist, charge.id, "publish", charge.version)
    if state == "paid":
        attempt = service.start_payment(building.resident, charge.id, "pay")
        service.simulate(building.resident, attempt.id, PaymentOutcome.SUCCEEDED)
        charge = service.charge_detail(building.specialist, charge.id)
    assert charge.status.value == state

    if operation == "list" and role != "neighbor":
        assert service.list_charges(actor, building.account) == ((charge,) if visible else ())
    elif operation == "list":
        with pytest.raises(HiddenResource):
            service.list_charges(actor, building.account)
    elif visible:
        assert service.charge_detail(actor, charge.id) == charge
    else:
        with pytest.raises(HiddenResource):
            service.charge_detail(actor, charge.id)
