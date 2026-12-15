"""PostgreSQL outbox and transactional, per-recipient inbox."""

import logging
from collections.abc import Callable
from email.message import EmailMessage
from smtplib import (
    SMTP,
    SMTPException,
    SMTPRecipientsRefused,
    SMTPResponseException,
    SMTPServerDisconnected,
)
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from pydantic_core import PydanticSerializationError
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from hms.application.delivery import REPORT, SUBJECTS, Envelope, Invalidator, Mailer
from hms.infrastructure.cache import summary_key

codec = TypeAdapter(Envelope)
log = logging.getLogger(__name__)
FIELDS = "id,event_type,aggregate_id,aggregate_version,schema_version,created_at,payload"
NEXT = text(
    f"SELECT {FIELDS} FROM outbox WHERE delivered_at IS NULL "
    "ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED"
)
READ = text(f"SELECT {FIELDS} FROM outbox WHERE id=:id")
CLAIM = text("""INSERT INTO inbox(id,consumer,event_id,status)
VALUES (:id,:consumer,:event,'processed') ON CONFLICT(consumer,event_id) DO NOTHING RETURNING id""")
MEMBERS = """ FROM membership m JOIN app_user u ON u.id=m.user_id
JOIN account a ON a.id=m.account_id
WHERE u.active AND m.revoked_at IS NULL AND a.closed_at IS NULL
AND m.created_at <= :created AND """
HOUSE = (
    MEMBERS
    + """a.house_id=:house AND EXISTS
(SELECT 1 FROM report WHERE id=:aggregate AND house_id=a.house_id
 AND status='published' AND version=:version)"""
)
PAYER = (
    MEMBERS
    + """a.id=:account AND EXISTS
(SELECT 1 FROM payment p JOIN charge c ON p.charge_id=c.id
 WHERE p.id=:payment AND p.actor_id=u.id AND c.id=:aggregate AND c.account_id=a.id
 AND c.version=:version AND p.status=:status)"""
)


def relay_one(
    engine: Engine,
    publish: Callable[[Envelope], None],
    quarantine: Callable[[UUID], None] | None = None,
) -> bool:
    with engine.begin() as conn:
        row = conn.execute(NEXT).mappings().first()
        if row is None:
            return False
        try:
            event = codec.validate_python(dict(row))
            publish(event)
        except (ValidationError, PydanticSerializationError):
            if quarantine is None:
                raise
            quarantine(row["id"])
        conn.execute(text("UPDATE outbox SET delivered_at=now() WHERE id=:id"), {"id": row["id"]})
    return True


def temporary_smtp(exc: SMTPException) -> bool:
    if isinstance(exc, SMTPRecipientsRefused):
        return any(400 <= code < 500 for code, _ in exc.recipients.values())
    if isinstance(exc, SMTPResponseException):
        return 400 <= exc.smtp_code < 500
    return isinstance(exc, SMTPServerDisconnected)


class Mailpit:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port

    def send(self, event: Envelope, user: UUID, address: str) -> None:
        msg = EmailMessage()
        msg["From"] = "HMS <noreply@hms.example>"
        msg["To"] = address
        msg["Message-ID"] = f"<{event.id}.{user}@hms.example>"
        msg["Subject"] = SUBJECTS[event.event_type]
        msg.set_content("???????? ?????? ? ???? ??????? HMS.")
        with SMTP(self.host, self.port, timeout=3) as smtp:
            smtp.send_message(msg)


def claim(conn: Connection, consumer: str, event: Envelope) -> UUID | None:
    # Uncommitted until the effect succeeds. A crash releases the unique key.
    id = uuid4()
    return id if conn.scalar(CLAIM, {"id": id, "consumer": consumer, "event": event.id}) else None


def ignore(conn: Connection, id: UUID) -> None:
    conn.execute(text("UPDATE inbox SET status='ignored' WHERE id=:id"), {"id": id})


def deliver(
    engine: Engine,
    consumer: str,
    event: Envelope,
    mail: Mailer,
    cache: Invalidator,
    heartbeat: Callable[[], None] = lambda: None,
) -> None:
    with engine.begin() as conn:
        marker = claim(conn, consumer, event)
        if marker is None:
            return
        if event.event_type not in SUBJECTS:
            log.warning("unknown_event", extra={"request_id": str(event.id)})
            ignore(conn, marker)
            return
        row = conn.execute(READ, {"id": event.id}).mappings().one_or_none()
        if event.schema_version != 1 or row is None or codec.validate_python(dict(row)) != event:
            raise ValueError("invalid_event")
        data = event.payload
        args: dict[str, object] = {
            "created": event.created_at,
            "aggregate": event.aggregate_id,
            "version": event.aggregate_version,
        }
        if consumer == "invalidate":
            if event.event_type != REPORT:
                raise ValueError("unexpected_route")
            previous = data.get("previous_report_id")
            if previous:
                cache.invalidate(
                    summary_key(UUID(data["house_id"]), data["period"], UUID(previous))
                )
            return
        if event.event_type == REPORT:
            query = HOUSE
            args["house"] = UUID(data["house_id"])
        else:
            query = PAYER
            args.update(
                account=UUID(data["account_id"]),
                payment=UUID(data["payment_id"]),
                status="succeeded" if event.event_type == "PaymentSucceeded" else "failed",
            )
        users = conn.scalars(text("SELECT DISTINCT u.id" + query + " ORDER BY u.id"), args).all()
        if not users:
            ignore(conn, marker)
        failure: SMTPException | None = None
        for user in users:
            heartbeat()
            # Separate commits preserve delivery progress across partial SMTP failures.
            with engine.begin() as recipient:
                mark = claim(recipient, f"notify:{user}", event)
                if mark is None:
                    continue
                address = recipient.scalar(
                    text("SELECT u.email" + query + " AND u.id=:user"), {**args, "user": user}
                )
                if address:
                    try:
                        mail.send(event, user, address)
                    except (SMTPRecipientsRefused, SMTPResponseException) as exc:
                        # Keep this recipient eligible for replay. Finish the other deliveries.
                        recipient.rollback()
                        if failure is None or temporary_smtp(exc):
                            failure = exc
                else:
                    ignore(recipient, mark)
        if failure is not None:
            raise failure
