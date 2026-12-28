from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from worker.ingestion.connectors.gdelt import GdeltConnector
from worker.ingestion.ratelimit import RedisRateLimiter

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"


def _transport(response: httpx.Response) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return response

    return httpx.MockTransport(handler)


class _NoWaitLimiter:
    """Test double: records that `wait()` was awaited, never actually sleeps."""

    def __init__(self) -> None:
        self.calls = 0

    async def wait(self) -> None:
        self.calls += 1


async def test_gdelt_connector_normal_page(test_salt: str) -> None:
    body = (FIXTURES / "gdelt_normal.json").read_bytes()
    limiter = _NoWaitLimiter()
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat OR Ahmedabad",
        gdelt_language="en",
        limiter=limiter,  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    # 4 articles in the fixture; the French one has an unmapped GDELT language
    # and must be dropped.
    assert len(items) == 3
    assert {i.language for i in items} == {"en", "hi", "gu"}
    assert limiter.calls == 1
    item = next(i for i in items if i.language == "en")
    assert "water contamination" in item.text
    assert item.url == "https://example-news.test/articles/gujarat-rumour-1"
    # GDELT never supplies a post body; text is the title alone.
    assert item.text == "Rumour about water contamination spreads in Anand district"


async def test_gdelt_connector_respects_since(test_salt: str) -> None:
    body = (FIXTURES / "gdelt_normal.json").read_bytes()
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(200, content=body)),
    )
    # All fixture articles are seen on 2026-01-15; ask for only after 09:05 UTC.
    items = await connector.fetch(datetime(2026, 1, 15, 9, 5, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].language == "gu"


async def test_gdelt_connector_empty_page(test_salt: str) -> None:
    body = (FIXTURES / "gdelt_empty.json").read_bytes()
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_gdelt_connector_malformed_rows_are_dropped_not_crashed(test_salt: str) -> None:
    body = (FIXTURES / "gdelt_malformed.json").read_bytes()
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].url == "https://example-news.test/articles/good-one"


async def test_gdelt_connector_non_json_response_returns_empty(test_salt: str) -> None:
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(200, text="<html>not json</html>")),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_gdelt_connector_rejected_query_logs_gdelt_own_error_text(
    test_salt: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Reproduces a real, live response from the GDELT DOC API for an
    over-long/rejected query (confirmed directly against the live endpoint,
    see docs/DECISIONS.md): HTTP 200, plain-text body, not JSON. Must not
    crash (same contract as any non-JSON response), and — the actual fix —
    must log GDELT's own error text, not just "non-JSON content", so this is
    distinguishable in logs from genuine emptiness."""
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(
            httpx.Response(200, text="Your query was too short or too long.")
        ),
    )
    with caplog.at_level("WARNING"):
        items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []
    assert "Your query was too short or too long." in caplog.text


async def test_gdelt_connector_rate_limited_response_raises_cleanly(test_salt: str) -> None:
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(429, text="slow down")),
    )
    with pytest.raises(httpx.HTTPStatusError):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))


async def test_gdelt_connector_builds_query_with_sourcecountry_and_sourcelang(
    test_salt: str,
) -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"articles": []})

    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Ahmedabad OR Surat",
        gdelt_language="hi",
        limiter=_NoWaitLimiter(),  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=httpx.MockTransport(handler),
    )
    await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert "sourcecountry:IN" in captured["query"]
    assert "sourcelang:hindi" in captured["query"]
    assert captured["mode"] == "ArtList"
    assert captured["format"] == "json"


async def test_gdelt_connector_calls_the_shared_limiter_before_each_request(
    test_salt: str,
) -> None:
    limiter = _NoWaitLimiter()
    connector = GdeltConnector(
        source_id=uuid4(),
        salt=test_salt,
        query="Gujarat",
        gdelt_language="en",
        limiter=limiter,  # type: ignore[arg-type]
        user_agent="tremor-ingestion-tests/0.1 (+https://example.test/contact)",
        transport=_transport(httpx.Response(200, json={"articles": []})),
    )
    assert limiter.calls == 0
    await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert limiter.calls == 1
    await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert limiter.calls == 2


# --- RedisRateLimiter itself: a real local Redis (not an external network
# call) shared by two separate limiter instances, standing in for two Celery
# worker processes racing to call GDELT at the same time. ---


async def test_redis_rate_limiter_spaces_out_concurrent_callers(redis_url: str) -> None:
    import asyncio
    import time

    key = f"test:gdelt-ratelimit:{uuid4()}"
    interval = 0.3
    limiter_a = RedisRateLimiter(redis_url=redis_url, key=key, min_interval_seconds=interval)
    limiter_b = RedisRateLimiter(redis_url=redis_url, key=key, min_interval_seconds=interval)

    start = time.monotonic()
    results = []

    async def _call(limiter: RedisRateLimiter) -> None:
        await limiter.wait()
        results.append(time.monotonic() - start)

    # Two "processes" reaching the shared limiter at effectively the same time.
    await asyncio.gather(_call(limiter_a), _call(limiter_b))

    results.sort()
    # The first caller should be let through close to immediately...
    assert results[0] < interval / 2
    # ...and the second must wait for its reserved slot, spaced at least one
    # full interval after the first.
    assert results[1] - results[0] >= interval * 0.9


async def test_redis_rate_limiter_single_caller_is_not_delayed(redis_url: str) -> None:
    import time

    key = f"test:gdelt-ratelimit-solo:{uuid4()}"
    limiter = RedisRateLimiter(redis_url=redis_url, key=key, min_interval_seconds=5.0)
    start = time.monotonic()
    await limiter.wait()
    assert time.monotonic() - start < 0.5
