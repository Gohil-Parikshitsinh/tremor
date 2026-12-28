from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from worker.ingestion.connectors.bluesky import BlueskyAuthError, BlueskyConnector

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"

_FAKE_HANDLE = "totally-fake-handle.bsky.social"
_FAKE_DISPLAY_NAME = "Totally Fake Display Name"
_FAKE_AVATAR_FRAGMENT = "fakeavatarblob"


def _route_transport(routes: dict[str, httpx.Response]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        for path, response in routes.items():
            if request.url.path == path:
                return response
        raise AssertionError(f"unexpected request: {request.url}")

    return httpx.MockTransport(handler)


async def test_bluesky_author_feed_no_credentials_still_runs(test_salt: str) -> None:
    page1 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page1.json").read_bytes())
    page2 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page2.json").read_bytes())

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.url.path == "/xrpc/app.bsky.feed.getAuthorFeed"
        return page1 if calls["n"] == 1 else page2

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        actor="boomlive.in",
        transport=httpx.MockTransport(handler),
    )
    assert connector.enabled is True
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 3
    assert calls["n"] == 2  # followed the cursor to page 2


async def test_bluesky_author_feed_pagination_cursor_is_followed(test_salt: str) -> None:
    page1 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page1.json").read_bytes())
    page2_body = (FIXTURES / "bluesky_author_feed_page2.json").read_bytes()

    seen_cursors: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cursors.append(request.url.params.get("cursor"))
        if len(seen_cursors) == 1:
            return page1
        return httpx.Response(200, content=page2_body)

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        actor="boomlive.in",
        transport=httpx.MockTransport(handler),
    )
    await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert seen_cursors == [None, "fake-page-2-cursor"]


async def test_bluesky_author_feed_respects_since_and_stops_early(test_salt: str) -> None:
    page1 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page1.json").read_bytes())
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return page1

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        actor="boomlive.in",
        transport=httpx.MockTransport(handler),
    )
    # Page 1 has posts at 10:00 and 09:00 UTC on 2026-01-20; ask for only after 09:30.
    items = await connector.fetch(datetime(2026, 1, 20, 9, 30, tzinfo=UTC))
    assert len(items) == 1
    assert "water shortage" in items[0].text
    # Stopped after page 1 (hit an older-than-`since` post), never requested page 2.
    assert calls["n"] == 1


async def test_bluesky_search_without_credentials_is_disabled(test_salt: str) -> None:
    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        search_query="Gujarat rumour",
        handle=None,
        app_password=None,
    )
    assert connector.enabled is False
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_bluesky_search_with_credentials_runs(test_salt: str) -> None:
    session_body = (FIXTURES / "bluesky_create_session.json").read_bytes()
    search_body = (FIXTURES / "bluesky_search_results.json").read_bytes()
    search_page2_body = (FIXTURES / "bluesky_search_results_page2.json").read_bytes()

    search_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/xrpc/com.atproto.server.createSession":
            return httpx.Response(200, content=session_body)
        if request.url.path == "/xrpc/app.bsky.feed.searchPosts":
            assert request.headers.get("authorization") == "Bearer fake.jwt.token"
            search_calls["n"] += 1
            return httpx.Response(
                200, content=search_body if search_calls["n"] == 1 else search_page2_body
            )
        raise AssertionError(f"unexpected request: {request.url}")

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        search_query="Gujarat rumour",
        handle="test-account-handle.bsky.social",
        app_password="fake-app-password-xxxx-yyyy-zzzz",
        transport=httpx.MockTransport(handler),
    )
    assert connector.enabled is True
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 1
    assert "curfew" in items[0].text


async def test_bluesky_auth_failure_raises_cleanly(test_salt: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/xrpc/com.atproto.server.createSession"
        return httpx.Response(401, json={"error": "AuthenticationRequired"})

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        search_query="Gujarat rumour",
        handle="test-account-handle.bsky.social",
        app_password="wrong-password",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(BlueskyAuthError):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))


async def test_bluesky_never_leaks_handle_displayname_or_avatar(test_salt: str) -> None:
    page1 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page1.json").read_bytes())
    page2 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page2.json").read_bytes())
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return page1 if calls["n"] == 1 else page2

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        actor="boomlive.in",
        transport=httpx.MockTransport(handler),
    )
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items  # sanity: fixtures actually produced items
    for item in items:
        dump = item.model_dump_json()
        assert _FAKE_HANDLE not in dump
        assert _FAKE_DISPLAY_NAME not in dump
        assert _FAKE_AVATAR_FRAGMENT not in dump
        # Only the salted hash of the DID should appear, never the DID itself.
        assert "did:plc:fakeauthordid000111" not in dump
        assert item.author_handle_hash is not None


async def test_bluesky_never_embeds_the_did_in_url_or_external_id(test_salt: str) -> None:
    page1 = httpx.Response(200, content=(FIXTURES / "bluesky_author_feed_page1.json").read_bytes())

    def handler(request: httpx.Request) -> httpx.Response:
        return page1

    connector = BlueskyConnector(
        source_id=uuid4(),
        salt=test_salt,
        actor="boomlive.in",
        transport=httpx.MockTransport(handler),
    )
    items = await connector.fetch(datetime(2026, 1, 20, 9, 30, tzinfo=UTC))
    assert len(items) == 1
    # No AT-proto-native URL omits the author's DID from its own address
    # (`at://<did>/...`), so `url` is left unset entirely rather than leak it;
    # the post's own `cid` (content hash, not author-derived) is the external_id.
    assert items[0].url is None
    assert items[0].external_id == "bafyfakecid001"
    assert "fakeauthordid000111" not in items[0].external_id
