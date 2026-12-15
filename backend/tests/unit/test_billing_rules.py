from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from hms.domain.billing import (
    Charge,
    ChargeLine,
    ChargeStatus,
    Payment,
    PaymentOutcome,
    PaymentStatus,
)
from hms.domain.errors import Conflict, InvalidInput
from hms.domain.values import Money, Period

NOW = datetime(2025, 1, 1, tzinfo=UTC)


@pytest.fixture
def draft() -> Charge:
    return Charge(
        uuid4(),
        uuid4(),
        Period(2025, 1),
        (
            ChargeLine(uuid4(), "Отопление", Money(125000)),
            ChargeLine(uuid4(), "Содержание жилья", Money(35050)),
        ),
    )


@pytest.fixture
def published(draft: Charge) -> Charge:
    return draft.publish()


@pytest.fixture
def pending(published: Charge) -> Payment:
    return published.start_payment(uuid4(), uuid4(), NOW)


@pytest.mark.parametrize(
    ("amount", "valid"),
    [
        (0, False),
        (1, True),
        (2, True),
        (99999999998, True),
        (99999999999, True),
        (100000000000, False),
    ],
)
def test_money_range_boundary(amount: int, valid: bool) -> None:
    if valid:
        assert Money(amount).minor == amount
    else:
        with pytest.raises(InvalidInput, match="^amount_out_of_range$"):
            Money(amount)


@pytest.mark.parametrize("size", [0, 1, 2, 49, 50, 51])
def test_charge_line_count_boundary(draft: Charge, size: int) -> None:
    lines = tuple(ChargeLine(uuid4(), str(i), Money(1)) for i in range(size))
    if size == 51:
        with pytest.raises(InvalidInput, match="^invalid_charge_lines$"):
            draft.revise(lines, draft.version)
    elif size == 0:
        with pytest.raises(InvalidInput, match="^charge_lines_required$"):
            draft.revise(lines, draft.version).publish()
    else:
        published = draft.revise(lines, draft.version).publish()
        assert published.status is ChargeStatus.PUBLISHED
        assert published.lines == lines
        assert published.total_minor == size


def test_charge_rejects_empty_name_duplicate_and_overflow(draft: Charge) -> None:
    for lines, reason in [
        ((ChargeLine(uuid4(), "   ", Money(1)),), "invalid_charge_lines"),
        ((draft.lines[0], ChargeLine(uuid4(), "ОТОПЛЕНИЕ", Money(1))), "invalid_charge_lines"),
        (
            (
                ChargeLine(uuid4(), "Одна", Money(99999999999)),
                ChargeLine(uuid4(), "Другая", Money(1)),
            ),
            "amount_out_of_range",
        ),
    ]:
        with pytest.raises(InvalidInput, match=f"^{reason}$"):
            draft.revise(lines, draft.version)


@pytest.mark.parametrize(
    ("seconds", "status"),
    [(899, PaymentStatus.PENDING), (900, PaymentStatus.FAILED), (901, PaymentStatus.FAILED)],
)
def test_attempt_expiry_boundary(pending: Payment, seconds: int, status: PaymentStatus) -> None:
    now = NOW + timedelta(seconds=seconds)
    result = pending.expire(now)
    assert result.status is status
    if status is PaymentStatus.PENDING:
        assert result is pending
    else:
        assert result == replace(
            pending,
            status=status,
            reason="expired",
            resolved_at=now,
            version=2,
        )
        assert result.expire(now + timedelta(minutes=1)) is result


@pytest.mark.parametrize(
    ("prior", "outcome", "expected", "reason"),
    [
        (PaymentStatus.PENDING, PaymentOutcome.SUCCEEDED, PaymentStatus.SUCCEEDED, None),
        (PaymentStatus.PENDING, PaymentOutcome.FAILED, PaymentStatus.FAILED, "declined"),
        (PaymentStatus.SUCCEEDED, PaymentOutcome.SUCCEEDED, PaymentStatus.SUCCEEDED, None),
        (PaymentStatus.FAILED, PaymentOutcome.FAILED, PaymentStatus.FAILED, "declined"),
        (PaymentStatus.SUCCEEDED, PaymentOutcome.FAILED, None, None),
        (PaymentStatus.FAILED, PaymentOutcome.SUCCEEDED, None, None),
    ],
    ids=[
        "success",
        "declined",
        "repeat-success",
        "repeat-decline",
        "reverse-success",
        "reverse-decline",
    ],
)
def test_attempt_resolution_table(
    pending: Payment,
    prior: PaymentStatus,
    outcome: PaymentOutcome,
    expected: PaymentStatus | None,
    reason: str | None,
) -> None:
    initial = (
        pending
        if prior is PaymentStatus.PENDING
        else pending.finish(
            PaymentOutcome(prior.value),
            NOW,
        )
    )
    now = NOW + timedelta(seconds=1)
    if expected is None:
        with pytest.raises(Conflict, match="^payment_outcome_conflict$"):
            initial.finish(outcome, now)
    elif prior is expected:
        assert initial.finish(outcome, now) is initial
        assert initial.expire(NOW + timedelta(minutes=16)) is initial
    else:
        assert initial.finish(outcome, now) == replace(
            pending,
            status=expected,
            resolved_at=now,
            reason=reason,
            version=2,
        )


@pytest.mark.parametrize("status", [ChargeStatus.DRAFT, ChargeStatus.PAID])
def test_charge_rejects_attempt_outside_payable_state(
    published: Charge, status: ChargeStatus
) -> None:
    charge = replace(published, status=status)
    with pytest.raises(Conflict, match="^charge_not_payable$"):
        charge.start_payment(uuid4(), uuid4(), NOW)


def test_charge_accepts_only_matching_final_attempt(
    draft: Charge,
    published: Charge,
    pending: Payment,
) -> None:
    success = pending.finish(PaymentOutcome.SUCCEEDED, NOW)
    decline = pending.finish(PaymentOutcome.FAILED, NOW)
    assert pending.amount.minor == 160050
    assert pending.charge_id == published.id
    assert pending.created_at == NOW
    assert published.balance_minor == 160050

    paid = published.record_payment(success)
    assert paid == replace(published, status=ChargeStatus.PAID, version=3)
    assert paid.balance_minor == 0
    assert published.record_payment(decline) == replace(published, version=3)

    for charge, attempt in (
        (draft, success),
        (paid, success),
        (published, pending),
        (published, replace(success, charge_id=uuid4())),
        (published, replace(success, amount=Money(160049))),
    ):
        with pytest.raises(Conflict, match="^payment_charge_mismatch$"):
            charge.record_payment(attempt)


def test_charge_edit_and_publish_transition_guards(draft: Charge, published: Charge) -> None:
    assert published == replace(draft, status=ChargeStatus.PUBLISHED, version=2)
    assert draft.revise((), 1) == replace(draft, lines=(), version=2)
    with pytest.raises(Conflict, match="^stale_version$"):
        draft.revise((), 2)
    with pytest.raises(Conflict, match="^charge_not_draft$"):
        published.revise((), 2)
    with pytest.raises(Conflict, match="^charge_not_draft$"):
        published.publish()


def test_new_attempt_keeps_supplied_identity(published: Charge) -> None:
    attempt_id, payer_id = uuid4(), uuid4()
    attempt = published.start_payment(attempt_id, payer_id, NOW)
    assert (attempt.id, attempt.actor_id, attempt.status) == (
        attempt_id,
        payer_id,
        PaymentStatus.PENDING,
    )
