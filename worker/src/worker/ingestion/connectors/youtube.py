"""`YouTubeConnector`: YouTube Data API v3 with an API key.

Recent videos from a configured channel or search query, plus their top-level
comments (`commentThreads.list` returns exactly the top-level comment of each
thread, which is what "top-level comments" means here). Satisfies
`contracts.interfaces.Connector`. Tracks quota use via `ingestion.quota.DailyQuota`
and stops issuing further calls once the configured daily budget would be
exceeded. Disabled (one clear log line) when `YOUTUBE_API_KEY` is absent.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from contracts.models import RawItem

from worker.ingestion.build import build_raw_item
from worker.ingestion.quota import DailyQuota

logger = logging.getLogger(__name__)

_API_BASE = "https://www.googleapis.com/youtube/v3"
_REQUEST_TIMEOUT = 15.0
_MAX_VIDEOS_PER_CYCLE = 25

# Approximate published unit costs (see docs/INGESTION.md for the source).
_COST_SEARCH_LIST = 100
_COST_COMMENT_THREADS_LIST = 1


class YouTubeAuthError(RuntimeError):
    """Raised when the YouTube Data API rejects our API key."""


class YouTubeConnector:
    """Fetches recent videos (by channel or search query) and their top-level comments."""

    def __init__(
        self,
        *,
        source_id: UUID,
        salt: str,
        api_key: str | None,
        channel_id: str | None = None,
        query: str | None = None,
        quota: DailyQuota,
        timeout: float = _REQUEST_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not channel_id and not query:
            raise ValueError("YouTubeConnector needs either channel_id or query")
        self._source_id = source_id
        self._salt = salt
        self._api_key = api_key
        self._channel_id = channel_id
        self._query = query
        self._quota = quota
        self._timeout = timeout
        # Test-only hook: a hand-made httpx.MockTransport, never used in production.
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    async def _search_videos(
        self, client: httpx.AsyncClient, since: datetime
    ) -> list[dict[str, Any]]:
        if not self._quota.can_spend(_COST_SEARCH_LIST):
            logger.info("youtube connector stopping: daily quota would be exceeded by search.list")
            return []
        params = {
            "key": self._api_key,
            "part": "snippet",
            "type": "video",
            "order": "date",
            "maxResults": _MAX_VIDEOS_PER_CYCLE,
            "publishedAfter": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "regionCode": "IN",
        }
        if self._channel_id:
            params["channelId"] = self._channel_id
        if self._query:
            params["q"] = self._query

        response = await client.get(f"{_API_BASE}/search", params=params)
        self._quota.spend(_COST_SEARCH_LIST)
        if response.status_code in (401, 403):
            raise YouTubeAuthError(
                f"YouTube Data API rejected the configured API key (HTTP {response.status_code})"
            )
        response.raise_for_status()
        return list(response.json().get("items", []))

    async def _video_to_raw_item(self, item: dict[str, Any]) -> RawItem | None:
        video_id = item.get("id", {}).get("videoId")
        snippet = item.get("snippet", {})
        if not video_id or not snippet:
            return None
        published_raw = snippet.get("publishedAt")
        if not published_raw:
            return None
        published_at = datetime.fromisoformat(published_raw.replace("Z", "+00:00"))
        title = snippet.get("title", "")
        description = snippet.get("description", "")
        raw_text = f"{title}\n{description}".strip()
        if not raw_text:
            return None
        return build_raw_item(
            source_id=self._source_id,
            external_id=f"video:{video_id}",
            url=f"https://www.youtube.com/watch?v={video_id}",
            # Only the uploading channel's id, never its display title, is used
            # as the author-identity input to hashing.
            author_handle=snippet.get("channelId"),
            raw_text=raw_text,
            published_at=published_at,
            collected_at=datetime.now(UTC),
            salt=self._salt,
        )

    async def _comments_for_video(
        self, client: httpx.AsyncClient, video_id: str, since: datetime
    ) -> list[RawItem]:
        if not self._quota.can_spend(_COST_COMMENT_THREADS_LIST):
            logger.info(
                "youtube connector stopping: daily quota would be exceeded by commentThreads.list"
            )
            return []
        params = {
            "key": self._api_key,
            "part": "snippet",
            "videoId": video_id,
            "order": "time",
            "maxResults": 100,
            "textFormat": "plainText",
        }
        response = await client.get(f"{_API_BASE}/commentThreads", params=params)
        self._quota.spend(_COST_COMMENT_THREADS_LIST)
        if response.status_code == 403:
            # Comments disabled on this video, or quota/auth: either way, skip
            # it without failing the whole cycle.
            logger.info("youtube comments unavailable for video %s (HTTP 403)", video_id)
            return []
        response.raise_for_status()

        items: list[RawItem] = []
        for thread in response.json().get("items", []):
            top_level = thread.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
            if not top_level:
                continue
            published_raw = top_level.get("publishedAt")
            if not published_raw:
                continue
            published_at = datetime.fromisoformat(published_raw.replace("Z", "+00:00"))
            if published_at < since:
                continue
            text = top_level.get("textOriginal") or top_level.get("textDisplay") or ""
            if not text:
                continue
            # Only the author's channel id is ever used as the author-identity
            # input to hashing; `authorDisplayName`/`authorChannelUrl` (the
            # API's actual display name and profile URL) are discarded here and
            # never reach a RawItem (see docs/INGESTION.md's privacy section
            # and `test_no_author_identity_leaks`).
            author_channel_id = top_level.get("authorChannelId", {}).get("value")
            raw_item = build_raw_item(
                source_id=self._source_id,
                external_id=f"comment:{thread.get('id')}",
                url=f"https://www.youtube.com/watch?v={video_id}&lc={thread.get('id')}",
                author_handle=author_channel_id,
                raw_text=text,
                published_at=published_at,
                collected_at=datetime.now(UTC),
                salt=self._salt,
            )
            if raw_item is not None:
                items.append(raw_item)
        return items

    async def fetch(self, since: datetime) -> list[RawItem]:
        if not self.enabled:
            logger.info("youtube connector disabled: YOUTUBE_API_KEY not set")
            return []

        items: list[RawItem] = []
        dropped = 0
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            videos = await self._search_videos(client, since)
            for video in videos:
                video_item = await self._video_to_raw_item(video)
                if video_item is None:
                    dropped += 1
                else:
                    items.append(video_item)

                video_id = video.get("id", {}).get("videoId")
                if not video_id:
                    continue
                items.extend(await self._comments_for_video(client, video_id, since))

        if dropped:
            logger.info("youtube connector dropped %d entries (missing fields)", dropped)
        return items
