"""Phase A2: a shared, Redis-backed minimum-interval rate limiter.

`GdeltConnector` must never issue GDELT DOC API requests closer together than
GDELT's own published etiquette (at most one request every 5 seconds) —
*across every Celery worker process*, not just within one. A per-process
in-memory limiter (like `ingestion/quota.DailyQuota`'s YouTube tracker, whose
own docs/DECISIONS.md PA-009 flags exactly this as a known limitation) can't
coordinate that; this module stores the shared state in Redis instead, which
every worker process already connects to as the Celery broker.
"""

from __future__ import annotations

import asyncio
import time

from redis.asyncio import Redis

# Reserves a slot atomically (read-modify-write would race across processes):
# every caller is handed back the time it's allowed to proceed, spaced at
# least `min_interval` seconds after the previously-reserved slot, and the key
# always holds the single next-allowed-request time. The key's own TTL is a
# few multiples of the interval so a stale key left behind by a crashed
# process doesn't permanently block the limiter (a fresh caller after the TTL
# expires just starts the sequence again from "now").
_RESERVE_SLOT_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local interval = tonumber(ARGV[2])
local next_allowed = tonumber(redis.call('GET', key))
if next_allowed == nil or next_allowed < now then
    next_allowed = now
end
redis.call('SET', key, tostring(next_allowed + interval), 'EX', math.ceil(interval * 10) + 1)
return tostring(next_allowed)
"""


class RedisRateLimiter:
    """`await limiter.wait()` blocks until this caller's reserved slot arrives.

    Every instance (in every process) that's constructed with the same
    `redis_url`/`key` shares one reservation queue, so concurrent callers
    across Celery workers are still spaced `min_interval_seconds` apart.
    """

    def __init__(self, *, redis_url: str, key: str, min_interval_seconds: float) -> None:
        self._redis_url = redis_url
        self._key = key
        self._min_interval = min_interval_seconds

    async def wait(self) -> None:
        client: Redis = Redis.from_url(self._redis_url)
        try:
            # Wall-clock time, not `time.monotonic()`: every caller shares one
            # Redis instance (the same broker every worker process already
            # connects to), so the reservation sequence only needs to agree
            # with itself, which a shared wall clock does across processes.
            now = time.time()
            start = float(
                await client.eval(
                    _RESERVE_SLOT_SCRIPT,
                    1,
                    self._key,
                    repr(now),
                    repr(self._min_interval),
                )
            )
            delay = start - now
            if delay > 0:
                await asyncio.sleep(delay)
        finally:
            await client.aclose()
