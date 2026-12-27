from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from worker.ingestion.connectors.youtube import YouTubeAuthError, YouTubeConnector
from worker.ingestion.quota import DailyQuota

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ingestion"


def _load(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def _connector(
    transport: httpx.MockTransport,
    *,
    salt: str,
    enabled: bool = True,
    quota: DailyQuota | None = None,
) -> YouTubeConnector:
    return YouTubeConnector(
        source_id=uuid4(),
        salt=salt,
        api_key="fake-api-key" if enabled else None,
        query="example gujarat news",
        quota=quota or DailyQuota(daily_limit=9000),
        transport=transport,
    )


def _normal_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/youtube/v3/search":
        return httpx.Response(200, json=_load("youtube_search.json"))
    if request.url.path == "/youtube/v3/commentThreads":
        return httpx.Response(200, json=_load("youtube_comment_threads.json"))
    raise AssertionError(f"unexpected request to {request.url}")


async def test_youtube_connector_normal_page(test_salt: str) -> None:
    connector = _connector(httpx.MockTransport(_normal_handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    external_ids = {i.external_id for i in items}
    # inventedvideo2 (empty title/description) and the empty comment are dropped.
    assert external_ids == {"video:inventedvideo1", "comment:inventedthread1"}


async def test_youtube_connector_never_leaks_author_identity(test_salt: str) -> None:
    connector = _connector(httpx.MockTransport(_normal_handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    dumped = "\n".join(i.model_dump_json() for i in items)
    assert "Invented Display Name" not in dumped
    assert "authorChannelUrl" not in dumped
    assert "UC_invented_commenter" not in dumped  # only its *hash* may appear


async def test_youtube_connector_disabled_without_api_key(test_salt: str) -> None:
    connector = _connector(
        httpx.MockTransport(lambda r: httpx.Response(500)), salt=test_salt, enabled=False
    )
    assert connector.enabled is False
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_youtube_connector_empty_result(test_salt: str) -> None:
    empty_search = {"kind": "youtube#searchListResponse", "items": []}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=empty_search)

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []


async def test_youtube_connector_quota_exhausted_stops_before_spending(test_salt: str) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=_load("youtube_search.json"))

    quota = DailyQuota(daily_limit=50)  # less than search.list's 100-unit cost
    connector = _connector(httpx.MockTransport(handler), salt=test_salt, quota=quota)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    assert items == []
    assert calls == []  # never even issued the request


async def test_youtube_connector_comments_disabled_on_video_is_skipped(test_salt: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/youtube/v3/search":
            return httpx.Response(200, json=_load("youtube_search.json"))
        if request.url.path == "/youtube/v3/commentThreads":
            return httpx.Response(403, json={"error": {"message": "commentsDisabled"}})
        raise AssertionError(request.url)

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    items = await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
    # Still get the one valid video item; just no comments for it.
    assert {i.external_id for i in items} == {"video:inventedvideo1"}


async def test_youtube_connector_auth_failure_raises(test_salt: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "API key not valid"}})

    connector = _connector(httpx.MockTransport(handler), salt=test_salt)
    with pytest.raises(YouTubeAuthError):
        await connector.fetch(datetime(2020, 1, 1, tzinfo=UTC))
