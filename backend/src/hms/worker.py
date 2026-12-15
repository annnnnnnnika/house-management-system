"""Run as python -m hms.worker relay or python -m hms.worker consume."""

import logging
import os
import signal
import sys
from datetime import UTC, datetime
from functools import partial
from smtplib import SMTPException
from threading import Event
from typing import Any
from uuid import UUID

import pika
from hms.application.delivery import DELAYS, REPORT, Envelope, retry_delay
from hms.infrastructure.cache import SummaryCache
from hms.infrastructure.database import build_engine
from hms.logging import configure_logging
from redis.exceptions import RedisError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from hms.infrastructure.delivery import Mailpit, codec, deliver, relay_one, temporary_smtp
from hms.progress import pulse

log = logging.getLogger("hms.worker")
TOPIC = "hms.events"
QUEUES = ("notify", "invalidate")


def topology(ch: Any) -> None:
    ch.exchange_declare(exchange=TOPIC, exchange_type="topic", durable=True)
    ch.queue_declare("relay.dlq", durable=True, arguments={"x-queue-type": "quorum"})
    for queue in QUEUES:
        ch.queue_declare(
            queue,
            durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": queue + ".dlq",
                "x-overflow": "reject-publish",
                "x-dead-letter-strategy": "at-least-once",
            },
        )
        ch.queue_bind(queue, TOPIC, routing_key="#" if queue == "notify" else REPORT)
        ch.queue_declare(queue + ".dlq", durable=True, arguments={"x-queue-type": "quorum"})
        for seconds in DELAYS:
            ch.queue_declare(
                f"{queue}.retry.{seconds}",
                durable=True,
                arguments={
                    "x-queue-type": "quorum",
                    "x-message-ttl": seconds * 1000,
                    "x-dead-letter-exchange": "",
                    "x-dead-letter-routing-key": queue,
                    "x-overflow": "reject-publish",
                    "x-dead-letter-strategy": "at-least-once",
                },
            )
    ch.basic_qos(prefetch_count=1)
    ch.confirm_delivery()


def publish(ch: Any, exchange: str, key: str, body: bytes, headers: dict[str, Any]) -> None:
    props = pika.BasicProperties(delivery_mode=2, content_type="application/json", headers=headers)
    ch.basic_publish(
        exchange=exchange, routing_key=key, body=body, properties=props, mandatory=True
    )


def temporary(exc: Exception) -> bool:
    if isinstance(exc, SMTPException):
        return temporary_smtp(exc)
    return isinstance(exc, (OSError, SQLAlchemyError, RedisError))


def consume_one(ch: Any, queue: str, engine: Engine, mail: Mailpit, cache: SummaryCache) -> bool:
    method, props, body = ch.basic_get(queue=queue, auto_ack=False)
    if not method:
        return False
    attempt = (props.headers or {}).get("attempt", 0)
    if type(attempt) is not int or attempt < 0:
        attempt = 0
    try:
        event = codec.validate_json(body)
        deliver(
            engine,
            queue,
            event,
            mail,
            cache,
            partial(keep_alive, ch),
        )
    except pika.exceptions.AMQPError:
        raise
    except Exception as exc:
        delay = retry_delay(attempt, temporary(exc))
        target = f"{queue}.retry.{delay}" if delay else queue + ".dlq"
        log.warning("delivery_failed", extra={"route": target, "status": type(exc).__name__})
        publish(
            ch,
            "",
            target,
            body,
            {
                "attempt": attempt + 1,
                "error": type(exc).__name__,
                "failed_at": datetime.now(UTC).isoformat(),
                "consumer": queue,
            },
        )
    ch.basic_ack(delivery_tag=method.delivery_tag)
    return True


def send_event(channel: Any, evt: Envelope) -> None:
    publish(channel, TOPIC, evt.event_type, codec.dump_json(evt), {})


def quarantine_event(channel: Any, event_id: UUID) -> None:
    publish(channel, "", "relay.dlq", str(event_id).encode(), {"error": "invalid_envelope"})
    log.warning("invalid_envelope", extra={"request_id": str(event_id), "route": "relay.dlq"})


def keep_alive(channel: Any) -> None:
    channel.connection.process_data_events(time_limit=0)
    pulse()


def replay_head(ch: Any, queue: str, expected: UUID) -> None:
    """Only remove the inspected head after a confirmed, single-queue publish."""
    if queue not in QUEUES:
        raise ValueError("invalid queue")
    method, _, body = ch.basic_get(queue=queue + ".dlq", auto_ack=False)
    if not method:
        raise ValueError("empty queue")
    if codec.validate_json(body).id != expected:
        raise ValueError("unexpected head")
    publish(ch, "", queue, body, {"attempt": 0})
    ch.basic_ack(delivery_tag=method.delivery_tag)


def main() -> None:
    mode = sys.argv[1]
    if mode == "replay":
        with pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"])) as conn:
            channel = conn.channel()
            topology(channel)
            replay_head(channel, sys.argv[2], UUID(sys.argv[3]))
        return
    if mode not in ("relay", "consume"):
        raise SystemExit("expected relay or consume")
    configure_logging("INFO")
    engine = build_engine(os.environ["DATABASE_URL"])
    params = pika.URLParameters(os.environ["AMQP_URL"])
    params.blocked_connection_timeout = 5
    params.socket_timeout = 3
    params.heartbeat = 30
    stopped = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.set())
    if mode == "consume":
        mail = Mailpit(os.environ["SMTP_HOST"], int(os.environ["SMTP_PORT"]))
        cache = SummaryCache(os.environ["VALKEY_URL"])
    while not stopped.is_set():
        pulse()
        try:
            with pika.BlockingConnection(params) as connection:
                ch = connection.channel()
                topology(ch)
                while not stopped.is_set():
                    pulse()
                    if mode == "relay":
                        busy = relay_one(
                            engine, partial(send_event, ch), partial(quarantine_event, ch)
                        )
                    else:
                        busy = False
                        for queue in QUEUES:
                            busy = consume_one(ch, queue, engine, mail, cache) or busy
                    connection.process_data_events(time_limit=0 if busy else 0.4)
        except Exception as exc:
            log.warning("delivery_unavailable", extra={"route": mode, "status": type(exc).__name__})
            stopped.wait(2)
    engine.dispose()


if __name__ == "__main__":
    main()
