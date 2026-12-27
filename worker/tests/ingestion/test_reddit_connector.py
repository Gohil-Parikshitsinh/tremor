from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from worker.ingestion.connectors.reddit import RedditAuthError, RedditConnector

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"


def _load(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def _connector(
    transport: httpx.MockTransport, *, salt: str, enabled: bool = True
) -> RedditConnector:
    return RedditConnector(
        source_id=uuid4(),
        subreddit="example",
        salt=salt,
        client_id="fake-client-id" if enabled else None,
        client_secret="fake-client-secret" if enabled else None,
        user_agent="tremor-tests/0.1",
        transport=transport,
    )


def _normal_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/v1/access_token":
        return httpx.Response(200, json=_load("reddit_token.json"))
    if request.url.path == "/r/example/new":
        return httpx.Response(
            200,
            json=_load("reddit_new_posts.json"),
            headers={"x-ratelimit-remaining": "99", "x-ratelimit-reset": "500"},
        )
    if request.url.path == "/r/example/comments":
        return httpx.Response(200, json=_load("reddit_comments.json"))
    raise AssertionError(f"unexpected request to {request.url}")


async def test_reddit_connector_normal_page(test_salt: str) -> None:
    connector = _connector(httpx.MockTransport(_normal_handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    external_ids = {i.external_id for i in items}
    # inventedpost2 (empty title/selftext) and the nested reply are dropped.
    assert external_ids == {"t3_inventedpost1", "t1_inventedcomment1"}


async def test_reddit_connector_disabled_without_credentials(test_salt: str) -> None:
    connector = _connector(
        httpx.MockTransport(lambda r: httpx.Response(500)), salt=test_salt, enabled=False
    )
    assert connector.enabled is False
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_reddit_connector_pagination(test_salt: str) -> None:
    page1 = {
        "kind": "Listing",
        "data": {
            "after": "t3_page2marker",
            "children": [
                {
                    "kind": "t3",
                    "data": {
                        "name": "t3_page1item",
                        "id": "page1item",
                        "title": "Page one post",
                        "selftext": "",
                        "author": "u1",
                        "created_utc": 1767600000.0,
                        "permalink": "/r/example/comments/page1item/x/",
                    },
                }
            ],
        },
    }
    page2 = {
        "kind": "Listing",
        "data": {
            "after": None,
            "children": [
                {
                    "kind": "t3",
                    "data": {
                        "name": "t3_page2item",
                        "id": "page2item",
                        "title": "Page two post",
                        "selftext": "",
                        "author": "u2",
                        "created_utc": 1767600001.0,
                        "permalink": "/r/example/comments/page2item/x/",
                    },
                }
            ],
        },
    }
    empty_comments = {"kind": "Listing", "data": {"after": None, "children": []}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/access_token":
            return httpx.Response(200, json=_load("reddit_token.json"))
        if request.url.path == "/r/example/new":
            if request.url.params.get("after") == "t3_page2marker":
                return httpx.Response(200, json=page2)
            return httpx.Response(200, json=page1)
        if request.url.path == "/r/example/comments":
            return httpx.Response(200, json=empty_comments)
        raise AssertionError(f"unexpected request to {request.url}")

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert {i.external_id for i in items} == {"t3_page1item", "t3_page2item"}


async def test_reddit_connector_empty_result(test_salt: str) -> None:
    empty = {"kind": "Listing", "data": {"after": None, "children": []}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/access_token":
            return httpx.Response(200, json=_load("reddit_token.json"))
        return httpx.Response(200, json=empty)

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_reddit_connector_rate_limited_listing_stops_gracefully(test_salt: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/access_token":
            return httpx.Response(200, json=_load("reddit_token.json"))
        return httpx.Response(429, text="slow down")

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_reddit_connector_malformed_item_is_dropped(test_salt: str) -> None:
    listing = {
        "kind": "Listing",
        "data": {
            "after": None,
            "children": [{"kind": "t3", "data": {"name": "t3_noauthorornothing"}}],
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/access_token":
            return httpx.Response(200, json=_load("reddit_token.json"))
        return httpx.Response(200, json=listing)

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_reddit_connector_auth_failure_raises(test_salt: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "invalid_grant"})

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    with pytest.raises(RedditAuthError):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))


async def test_reddit_connector_never_leaks_raw_author_handle(test_salt: str) -> None:
    connector = _connector(httpx.MockTransport(_normal_handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    dumped = "\n".join(i.model_dump_json() for i in items)
    assert "invented_user_one" not in dumped
    assert "invented_commenter_one" not in dumped
