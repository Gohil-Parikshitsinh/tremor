from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from worker.ingestion.connectors.rss import RssConnector

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"


def _transport(response: httpx.Response) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return response

    return httpx.MockTransport(handler)


async def test_rss_connector_normal_page(test_salt: str) -> None:
    body = (FIXTURES / "rss_normal.xml").read_bytes()
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body, headers={"ETag": "W/\"abc\""})),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 2
    assert {i.external_id for i in items} == {
        "https://example.test/articles/1",
        "https://example.test/articles/2",
    }
    assert connector.etag == 'W/"abc"'
    item = next(i for i in items if i.external_id == "https://example.test/articles/1")
    assert "Monday" in item.text
    assert "<b>" not in item.text


async def test_rss_connector_respects_since(test_salt: str) -> None:
    body = (FIXTURES / "rss_normal.xml").read_bytes()
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body)),
    )
    # Both items are at 08:00 and 09:30 UTC on 2026-01-06; ask for only after 09:00.
    items = await connector.fetch(datetime(2026, 1, 6, 9, 0, tzinfo=UTC))
    assert len(items) == 1
    assert "Weekend" in items[0].text


async def test_rss_connector_empty_feed(test_salt: str) -> None:
    body = (FIXTURES / "rss_empty.xml").read_bytes()
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_rss_connector_not_modified_short_circuits(test_salt: str) -> None:
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        etag='"etag-from-last-time"',
        transport=_transport(httpx.Response(304)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []
    assert connector.not_modified is True


async def test_rss_connector_malformed_feed_does_not_crash(test_salt: str) -> None:
    body = (FIXTURES / "rss_malformed.xml").read_bytes()
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body)),
    )
    # feedparser is lenient; this should not raise, whatever it manages to parse.
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert isinstance(items, list)


async def test_rss_connector_rate_limited_response_raises_cleanly(test_salt: str) -> None:
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(429, text="slow down")),
    )
    with pytest.raises(httpx.HTTPStatusError):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))


def _redirecting_transport(
    redirect_to: str, final_response: httpx.Response
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == redirect_to:
            return final_response
        return httpx.Response(302, headers={"Location": redirect_to})

    return httpx.MockTransport(handler)


# --- Phase A2 --- follow_redirects / strip_title_suffix (PA2-007) ---


async def test_rss_connector_follows_redirects(test_salt: str) -> None:
    body = (FIXTURES / "rss_normal.xml").read_bytes()
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/redirecting-feed.xml",
        salt=test_salt,
        transport=_redirecting_transport(
            "https://example.test/final-feed.xml", httpx.Response(200, content=body)
        ),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 2


async def test_rss_connector_strips_google_news_title_suffix_when_enabled(
    test_salt: str,
) -> None:
    body = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>Clash over factory closure rumours - Example Outlet</title>
<link>https://example.test/articles/clash-1</link>
<guid>clash-1</guid>
<pubDate>Tue, 06 Jan 2026 08:00:00 GMT</pubDate>
</item>
</channel></rss>"""
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://news.google.test/rss/search",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body)),
        strip_title_suffix=True,
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].text.startswith("Clash over factory closure rumours")
    assert "Example Outlet" not in items[0].text


async def test_rss_connector_title_suffix_untouched_when_flag_is_off(test_salt: str) -> None:
    body = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>Headline - With A Hyphen - Example Outlet</title>
<link>https://example.test/articles/clash-2</link>
<guid>clash-2</guid>
<pubDate>Tue, 06 Jan 2026 08:00:00 GMT</pubDate>
</item>
</channel></rss>"""
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body)),
        # strip_title_suffix defaults to False: existing feeds are unaffected.
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].text.startswith("Headline - With A Hyphen - Example Outlet")


async def test_rss_connector_malformed_item_missing_id_is_dropped(test_salt: str) -> None:
    body = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>No link or guid at all</title>
<description>Nothing to key this item by.</description>
<pubDate>Tue, 06 Jan 2026 08:00:00 GMT</pubDate>
</item>
</channel></rss>"""
    connector = RssConnector(
        source_id=uuid4(),
        feed_url="https://example.test/feed.xml",
        salt=test_salt,
        transport=_transport(httpx.Response(200, content=body)),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []
