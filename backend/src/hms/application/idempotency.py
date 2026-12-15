import re
from datetime import datetime, timedelta
from uuid import UUID

from hms.application.ports import Actor, Journal, Outcome, Receipt
from hms.domain.errors import Conflict, InvalidInput

RECEIPT_TTL = timedelta(hours=24)
KEY = re.compile(r"[A-Za-z0-9._-]{1,128}")


def replay[T: Outcome](
    journal: Journal,
    actor: Actor,
    operation: str,
    key: str,
    target: UUID | str,
    now: datetime,
    result_type: type[T],
) -> T | None:
    if not KEY.fullmatch(key):
        raise InvalidInput("invalid_idempotency_key")
    receipt = journal.receipt_for_update(actor.id, operation, key)
    if receipt is None or receipt.expires_at <= now:
        return None
    if receipt.fingerprint != str(target):
        raise InvalidInput("idempotency_key_reused")
    if not isinstance(receipt.result, result_type):
        raise Conflict("invalid_receipt")
    return receipt.result


def remember(
    journal: Journal,
    actor: Actor,
    operation: str,
    key: str,
    target: UUID | str,
    result: Outcome,
    now: datetime,
) -> None:
    journal.save_receipt(Receipt(actor.id, operation, key, str(target), result, now + RECEIPT_TTL))
