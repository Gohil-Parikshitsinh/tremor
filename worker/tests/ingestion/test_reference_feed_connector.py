from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
from worker.ingestion.connectors.reference import ReferenceFeedConnector

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"


def _transport(response: httpx.Response) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return response

    return httpx.MockTransport(handler)


async def test_reference_feed_connector_normal_page() -> None:
    body = (FIXTURES / "reference_feed_normal.xml").read_bytes()
    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        transport=_transport(httpx.Response(200, content=body, headers={"ETag": '"fc-etag"'})),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 2
    assert {i.url for i in items} == {
        "https://example-factcheck.test/articles/fc-1",
        "https://example-factcheck.test/articles/fc-2",
    }
    item = next(i for i in items if i.url.endswith("fc-1"))
    assert "factory fire" in item.title
    assert item.language == "en"
    assert item.claims == []
    assert connector.etag == '"fc-etag"'


async def test_reference_feed_connector_respects_since() -> None:
    body = (FIXTURES / "reference_feed_normal.xml").read_bytes()
    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2026, 1, 7, 10, 0, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].url.endswith("fc-2")


async def test_reference_feed_connector_empty_feed() -> None:
    body = (FIXTURES / "rss_empty.xml").read_bytes()
    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_reference_feed_connector_not_modified_short_circuits() -> None:
    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        etag='"stale-etag"',
        transport=_transport(httpx.Response(304)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []
    assert connector.not_modified is True


async def test_reference_feed_connector_missing_link_is_dropped() -> None:
    body = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>No link at all</title>
<description>Nothing to key this item by.</description>
<pubDate>Tue, 06 Jan 2026 08:00:00 GMT</pubDate>
</item>
</channel></rss>"""
    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_reference_feed_connector_sends_a_descriptive_user_agent() -> None:
    body = (FIXTURES / "reference_feed_normal.xml").read_bytes()
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        return httpx.Response(200, content=body)

    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        user_agent="tremor-ingestion/0.1 (+https://example.test/contact)",
        transport=httpx.MockTransport(handler),
    )
    await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert seen_headers.get("user-agent") == "tremor-ingestion/0.1 (+https://example.test/contact)"


async def test_reference_feed_connector_keeps_unclassifiable_language_as_none() -> None:
    body = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>!!! *** 123 456 ???</title>
<link>https://example-factcheck.test/articles/fc-3</link>
<guid>fc-3</guid>
<description></description>
<pubDate>Tue, 06 Jan 2026 08:00:00 GMT</pubDate>
</item>
</channel></rss>"""
    connector = ReferenceFeedConnector(
        source_id=uuid4(),
        feed_url="https://example-factcheck.test/feed.xml",
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    # Kept (reference evidence is never dropped for being language-ambiguous),
    # just with language=None rather than a guess.
    assert len(items) == 1
    assert items[0].language is None
