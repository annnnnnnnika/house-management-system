from datetime import UTC, datetime
from smtplib import SMTPDataError
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import pytest
from redis.exceptions import RedisError

from hms.application.delivery import Envelope
from hms.infrastructure.cache import SummaryCache
from hms.infrastructure.delivery import Mailpit, codec, deliver, relay_one
from hms.progress import healthy, pulse
from hms.worker import consume_one, quarantine_event, replay_head, temporary, topology


def test_cache_miss_and_invalidation_failure() -> None:
    cache = SummaryCache("redis://localhost")
    id = uuid4()
    with patch.object(cache, "client") as client:
        client.mget.return_value = [b"12"]
        assert cache.totals({id: "a"}) == {id: 12}
        client.mget.return_value = [None]
        assert cache.totals({id: "a"}) == {}
        client.mget.side_effect = RedisError
        assert cache.totals({id: "a"}) is None
        client.pipeline.side_effect = RedisError
        cache.store({"a": 12})
        client.delete.side_effect = RedisError
        with pytest.raises(RedisError):
            cache.invalidate("a")


def event() -> Envelope:
    return Envelope(
        id=uuid4(),
        event_type="PaymentSucceeded",
        aggregate_id=uuid4(),
        aggregate_version=1,
        schema_version=1,
        created_at=datetime.now(UTC),
        payload={},
    )


@pytest.mark.parametrize(
    "attempt,suffix", [(0, "retry.5"), (1, "retry.30"), (2, "retry.120"), (3, "dlq")]
)
def test_retry_routes_and_confirms(attempt: int, suffix: str) -> None:
    ch = Mock()
    topology(ch)
    ch.confirm_delivery.assert_called_once()
    props = Mock(headers={"attempt": attempt})
    ch.basic_get.return_value = Mock(delivery_tag=7), props, codec.dump_json(event())
    with patch("hms.worker.deliver", side_effect=OSError):
        assert consume_one(ch, "notify", Mock(), Mock(), Mock())
        assert ch.basic_publish.call_args.kwargs["routing_key"] == "notify." + suffix
        ch.basic_ack.assert_called_once_with(delivery_tag=7)
        ch.basic_publish.side_effect = OSError
        with pytest.raises(OSError):
            consume_one(ch, "notify", Mock(), Mock(), Mock())
        assert ch.basic_ack.call_count == 1


def test_bad_event_goes_straight_to_dlq() -> None:
    ch = Mock()
    ch.basic_get.return_value = Mock(), Mock(headers={}), b"{"
    consume_one(ch, "invalidate", Mock(), Mock(), Mock())
    assert ch.basic_publish.call_args.kwargs["routing_key"] == "invalidate.dlq"
    assert temporary(SMTPDataError(451, b"later"))
    assert not temporary(SMTPDataError(550, b"never"))


def test_mail_id_stable() -> None:
    evt, user = event(), uuid4()
    with patch("hms.infrastructure.delivery.SMTP") as smtp:
        for _ in range(2):
            Mailpit("mailpit", 1025).send(evt, user, "a@hms.example")
        calls = smtp.return_value.__enter__.return_value.send_message.call_args_list
        assert calls[0].args[0]["Message-ID"] == calls[1].args[0]["Message-ID"]


def test_replay_checks_identity_before_ack() -> None:
    ch = Mock()
    evt = event()
    ch.basic_get.return_value = Mock(), Mock(), codec.dump_json(evt)
    with pytest.raises(ValueError):
        replay_head(ch, "notify", uuid4())
    ch.basic_ack.assert_not_called()
    replay_head(ch, "notify", evt.id)
    assert ch.basic_publish.call_args.kwargs["routing_key"] == "notify"
    ch.basic_ack.assert_called_once()


def test_invalid_outbox_requires_quarantine_confirmation() -> None:
    engine = MagicMock()
    conn = engine.begin.return_value.__enter__.return_value
    key = uuid4()
    conn.execute.return_value.mappings.return_value.first.return_value = {"id": key}
    publish = Mock()
    quarantine = Mock(side_effect=OSError)
    with pytest.raises(OSError):
        relay_one(engine, publish, quarantine)
    assert conn.execute.call_count == 1
    quarantine.side_effect = None
    assert relay_one(engine, publish, quarantine)
    quarantine.assert_called_with(key)
    assert conn.execute.call_count == 3
    publish.assert_not_called()
    channel = Mock()
    quarantine_event(channel, key)
    sent = channel.basic_publish.call_args.kwargs
    assert sent["routing_key"] == "relay.dlq"
    assert sent["body"] == str(key).encode()
    assert sent["mandatory"]


def test_rejected_recipient_does_not_block_next_address() -> None:
    evt = Envelope(
        uuid4(), "ReportPublished", uuid4(), 1, 1, datetime.now(UTC), {"house_id": str(uuid4())}
    )
    engine = MagicMock()
    outer, first, second = MagicMock(), MagicMock(), MagicMock()
    engine.begin.side_effect = [outer, first, second]
    conn = outer.__enter__.return_value
    conn.execute.return_value.mappings.return_value.one_or_none.return_value = codec.dump_python(
        evt
    )
    users = [uuid4(), uuid4()]
    conn.scalars.return_value.all.return_value = users
    first.__enter__.return_value.scalar.side_effect = [uuid4(), "first@hms.example"]
    second.__enter__.return_value.scalar.side_effect = [uuid4(), "second@hms.example"]
    mail = Mock()
    mail.send.side_effect = [SMTPDataError(550, b"rejected"), None]
    with pytest.raises(SMTPDataError):
        deliver(engine, "notify", evt, mail, Mock())
    first.__enter__.return_value.rollback.assert_called_once()
    mail.send.assert_called_with(evt, users[1], "second@hms.example")
    second.__exit__.assert_called_once_with(None, None, None)


def test_progress_expires() -> None:
    with patch("hms.progress.MARKER") as marker, patch("hms.progress._next_write", 0):
        marker.stat.side_effect = FileNotFoundError
        assert not healthy()
        pulse()
        marker.touch.assert_called_once()
        marker.stat.side_effect = None
        marker.stat.return_value.st_mtime = 100
        with patch("hms.progress.time", return_value=130):
            assert healthy()
        with patch("hms.progress.time", return_value=175):
            assert not healthy()
