"""`BlueskyConnector`: AT Protocol (Bluesky), via plain `httpx` calls (no SDK
dependency — a small, documented surface, matching this project's existing
`RedditConnector`/`YouTubeConnector` style).

One instance covers exactly one configured source:

- an **author feed** (`actor` set): the public, unauthenticated AppView
  (`public.api.bsky.app`) — no login needed, always enabled.
- a **keyword search** (`search_query` set): needs a free account's app
  password (`BLUESKY_HANDLE`/`BLUESKY_APP_PASSWORD`); disabled (one clear log
  line, returns `[]`) when either is missing.

Privacy: only the post author's **DID** (an opaque identifier, like
`YouTubeConnector`'s `authorChannelId`) is ever hashed into
`author_handle_hash`; the handle, display name and avatar URL an AT Protocol
response always includes alongside it are read and immediately discarded —
see docs/DECISIONS.md PA2-005.

Satisfies `contracts.interfaces.Connector`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from contracts.models import RawItem

from worker.ingestion.build import build_raw_item

logger = logging.getLogger(__name__)

_PUBLIC_API_BASE = "https://public.api.bsky.app"
_PDS_BASE = "https://bsky.social"
_PAGE_SIZE = 50
_MAX_PAGES = 5
_REQUEST_TIMEOUT = 15.0


class BlueskyAuthError(RuntimeError):
    """Raised when Bluesky's `createSession` rejects the configured app password."""


def _parse_created_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        # AT Protocol timestamps are RFC 3339 (`...Z` or an explicit offset).
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class BlueskyConnector:
    """Fetches one configured public author feed, or (with credentials) one
    configured keyword search."""

    def __init__(
        self,
        *,
        source_id: UUID,
        salt: str,
        actor: str | None = None,
        search_query: str | None = None,
        handle: str | None = None,
        app_password: str | None = None,
        timeout: float = _REQUEST_TIMEOUT,
        max_pages: int = _MAX_PAGES,
        page_size: int = _PAGE_SIZE,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._source_id = source_id
        self._salt = salt
        self._actor = actor
        self._search_query = search_query
        self._handle = handle
        self._app_password = app_password
        self._timeout = timeout
        self._max_pages = max_pages
        self._page_size = page_size
        # Test-only hook: a hand-made httpx.MockTransport, never used in production.
        self._transport = transport

    @property
    def enabled(self) -> bool:
        if self._actor:
            return True
        return bool(self._search_query and self._handle and self._app_password)

    async def _create_session(self, client: httpx.AsyncClient) -> str:
        response = await client.post(
            f"{_PDS_BASE}/xrpc/com.atproto.server.createSession",
            json={"identifier": self._handle, "password": self._app_password},
        )
        if response.status_code in (400, 401):
            raise BlueskyAuthError(
                f"Bluesky rejected the configured app password (HTTP {response.status_code})"
            )
        response.raise_for_status()
        token = response.json().get("accessJwt")
        if not token:
            raise BlueskyAuthError("Bluesky's createSession response had no accessJwt")
        return str(token)

    def _post_view_to_raw_item(self, post: dict[str, Any]) -> RawItem | None:
        author = post.get("author") or {}
        did = author.get("did")
        record = post.get("record") or {}
        text = record.get("text") or ""
        # `cid` (a hash of the post's own content) is used as the external_id
        # instead of `uri` (which embeds the author's DID, `at://<did>/...`):
        # every other connector builds `url`/`external_id` from the *post's*
        # own identifier, never the author's (see YouTubeConnector's video_id/
        # comment id vs. its separately-hashed authorChannelId) — no public
        # bsky.app web link exists that doesn't embed either the DID or the
        # handle, so `url` is left unset rather than leak either one.
        cid = post.get("cid")
        if not did or not cid or not text:
            return None
        published_at = _parse_created_at(record.get("createdAt")) or datetime.now(UTC)
        return build_raw_item(
            source_id=self._source_id,
            external_id=str(cid),
            url=None,
            # Only the DID (an opaque identifier) is ever passed in here, so
            # only its salted hash reaches storage — never the handle,
            # displayName or avatar this same `author` object also carries.
            author_handle=str(did),
            raw_text=text,
            published_at=published_at,
            collected_at=datetime.now(UTC),
            salt=self._salt,
        )

    async def _fetch_author_feed(self, client: httpx.AsyncClient, since: datetime) -> list[RawItem]:
        items: list[RawItem] = []
        dropped = 0
        cursor: str | None = None
        for _ in range(self._max_pages):
            params: dict[str, Any] = {"actor": self._actor, "limit": self._page_size}
            if cursor:
                params["cursor"] = cursor
            response = await client.get(
                f"{_PUBLIC_API_BASE}/xrpc/app.bsky.feed.getAuthorFeed", params=params
            )
            response.raise_for_status()
            payload = response.json()
            feed = payload.get("feed") or []
            if not feed:
                break

            stop = False
            for entry in feed:
                post = entry.get("post") or {}
                record = post.get("record") or {}
                published_at = _parse_created_at(record.get("createdAt"))
                if published_at is not None and published_at < since:
                    # getAuthorFeed is newest-first: once we hit an older post
                    # there's nothing more recent left on later pages either.
                    stop = True
                    break
                raw_item = self._post_view_to_raw_item(post)
                if raw_item is None:
                    dropped += 1
                    continue
                items.append(raw_item)

            cursor = payload.get("cursor")
            if stop or not cursor:
                break

        if dropped:
            logger.info(
                "bluesky connector (actor=%r) dropped %d entries (unsupported language or "
                "missing fields)",
                self._actor,
                dropped,
            )
        return items

    async def _fetch_search(self, client: httpx.AsyncClient, since: datetime) -> list[RawItem]:
        token = await self._create_session(client)
        headers = {"Authorization": f"Bearer {token}"}

        items: list[RawItem] = []
        dropped = 0
        cursor: str | None = None
        for _ in range(self._max_pages):
            params: dict[str, Any] = {"q": self._search_query, "limit": self._page_size}
            if cursor:
                params["cursor"] = cursor
            response = await client.get(
                f"{_PDS_BASE}/xrpc/app.bsky.feed.searchPosts", params=params, headers=headers
            )
            if response.status_code in (401, 403):
                raise BlueskyAuthError(
                    f"Bluesky rejected the search request (HTTP {response.status_code})"
                )
            response.raise_for_status()
            payload = response.json()
            posts = payload.get("posts") or []
            if not posts:
                break

            for post in posts:
                record = post.get("record") or {}
                published_at = _parse_created_at(record.get("createdAt"))
                if published_at is not None and published_at < since:
                    continue
                raw_item = self._post_view_to_raw_item(post)
                if raw_item is None:
                    dropped += 1
                    continue
                items.append(raw_item)

            cursor = payload.get("cursor")
            if not cursor:
                break

        if dropped:
            logger.info(
                "bluesky search connector (query=%r) dropped %d entries",
                self._search_query,
                dropped,
            )
        return items

    async def fetch(self, since: datetime) -> list[RawItem]:
        if not self.enabled:
            if self._search_query:
                logger.info(
                    "bluesky search connector (query=%r) disabled: BLUESKY_HANDLE/"
                    "BLUESKY_APP_PASSWORD not set",
                    self._search_query,
                )
            else:
                logger.info("bluesky connector disabled: no actor or search_query configured")
            return []

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            if self._actor:
                return await self._fetch_author_feed(client, since)
            return await self._fetch_search(client, since)
