import logging
from typing import cast
from uuid import UUID

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from hms.domain.values import MAX_MINOR

log = logging.getLogger(__name__)


def summary_key(house: UUID, period: str, report: UUID) -> str:
    return f"hms:summary:v1:{house}:{period}:{report}"


class SummaryCache:
    def __init__(self, url: str, ttl: int = 60) -> None:
        self.ttl = ttl
        self.client = Redis.from_url(
            url, socket_timeout=0.25, socket_connect_timeout=0.25, retry=Retry(NoBackoff(), 0)
        )

    def totals(self, keys: dict[UUID, str]) -> dict[UUID, int] | None:
        if not keys:
            return {}
        try:
            values = cast(list[bytes | None], self.client.mget(list(keys.values())))
            return {
                id: int(v)
                for id, v in zip(keys, values, strict=True)
                if isinstance(v, bytes) and v.isdigit() and len(v) <= 11 and 0 < int(v) <= MAX_MINOR
            }
        except RedisError:
            log.warning("cache_read_failed")
            return None

    def store(self, totals: dict[str, int]) -> None:
        if not totals:
            return
        try:
            with self.client.pipeline(transaction=False) as pipe:
                for key, value in totals.items():
                    pipe.set(key, value, ex=self.ttl)
                pipe.execute()
        except RedisError:
            log.warning("cache_write_failed")

    def invalidate(self, key: str) -> None:
        # A failed invalidation must be retried by the consumer.
        self.client.delete(key)
