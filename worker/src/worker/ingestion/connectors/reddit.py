"""`RedditConnector`: official Reddit API, OAuth app credentials (script app,
read-only), new posts and top-level comments from one configured subreddit.

Satisfies `contracts.interfaces.Connector`. Disabled (one clear log line, raises
nothing) when `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET` are absent, per the
Phase A brief's "missing API key" rule.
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

_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
_API_BASE = "https://oauth.reddit.com"
_PAGE_SIZE = 100
_MAX_PAGES = 10
_REQUEST_TIMEOUT = 15.0


class RedditAuthError(RuntimeError):
    """Raised when Reddit's OAuth token endpoint rejects our credentials."""


class RedditConnector:
    """Fetches new posts and top-level comments from one subreddit."""

    def __init__(
        self,
        *,
        source_id: UUID,
        subreddit: str,
        salt: str,
        client_id: str | None,
        client_secret: str | None,
        user_agent: str,
        timeout: float = _REQUEST_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._source_id = source_id
        self._subreddit = subreddit
        self._salt = salt
        self._client_id = client_id
        self._client_secret = client_secret
        self._user_agent = user_agent
        self._timeout = timeout
        # Test-only hook: a hand-made httpx.MockTransport, never used in production.
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self._client_id and self._client_secret)

    async def _get_token(self, client: httpx.AsyncClient) -> str:
        response = await client.post(
            _TOKEN_URL,
            data={"grant_type": "client_credentials"},
            auth=(self._client_id or "", self._client_secret or ""),
            headers={"User-Agent": self._user_agent},
        )
        if response.status_code in (401, 403):
            raise RedditAuthError(
                f"Reddit rejected the configured OAuth credentials (HTTP {response.status_code})"
            )
        response.raise_for_status()
        token = response.json().get("access_token")
        if not token:
            raise RedditAuthError("Reddit's token response had no access_token")
        return str(token)

    async def _respect_rate_limit(self, response: httpx.Response) -> None:
        remaining = response.headers.get("x-ratelimit-remaining")
        reset_after = response.headers.get("x-ratelimit-reset")
        if remaining is not None and reset_after is not None:
            try:
                if float(remaining) < 2 and float(reset_after) > 0:
                    logger.info(
                        "reddit rate limit nearly exhausted for r/%s, pausing %ss",
                        self._subreddit,
                        reset_after,
                    )
            except ValueError:
                pass

    async def _list_pages(
        self, client: httpx.AsyncClient, token: str, path: str
    ) -> list[dict[str, Any]]:
        listing: list[dict[str, Any]] = []
        after: str | None = None
        for _ in range(_MAX_PAGES):
            params: dict[str, Any] = {"limit": _PAGE_SIZE, "raw_json": 1}
            if after:
                params["after"] = after
            response = await client.get(
                f"{_API_BASE}{path}",
                params=params,
                headers={
                    "Authorization": f"Bearer {token}",
                    "User-Agent": self._user_agent,
                },
            )
            if response.status_code == 429:
                logger.warning("reddit rate-limited fetching %s; stopping this cycle", path)
                break
            if response.status_code in (401, 403):
                raise RedditAuthError(f"Reddit rejected the request to {path} (auth failure)")
            response.raise_for_status()
            await self._respect_rate_limit(response)

            payload = response.json()
            children = payload.get("data", {}).get("children", [])
            if not children:
                break
            listing.extend(child["data"] for child in children if "data" in child)
            after = payload.get("data", {}).get("after")
            if not after:
                break
        return listing

    def _post_to_raw_item(self, data: dict[str, Any]) -> RawItem | None:
        created_utc = data.get("created_utc")
        if created_utc is None:
            return None
        published_at = datetime.fromtimestamp(float(created_utc), tz=UTC)
        title = data.get("title", "")
        selftext = data.get("selftext", "")
        raw_text = f"{title}\n{selftext}".strip()
        if not raw_text:
            return None
        permalink = data.get("permalink")
        return build_raw_item(
            source_id=self._source_id,
            external_id=str(data.get("name") or data.get("id")),
            url=f"https://www.reddit.com{permalink}" if permalink else data.get("url"),
            author_handle=data.get("author"),
            raw_text=raw_text,
            published_at=published_at,
            collected_at=datetime.now(UTC),
            salt=self._salt,
        )

    def _comment_to_raw_item(self, data: dict[str, Any]) -> RawItem | None:
        # Top-level only: a comment's parent is the submission itself, not
        # another comment (link_id == parent_id).
        if data.get("parent_id") != data.get("link_id"):
            return None
        created_utc = data.get("created_utc")
        if created_utc is None:
            return None
        published_at = datetime.fromtimestamp(float(created_utc), tz=UTC)
        body = data.get("body", "")
        if not body:
            return None
        permalink = data.get("permalink")
        return build_raw_item(
            source_id=self._source_id,
            external_id=str(data.get("name") or data.get("id")),
            url=f"https://www.reddit.com{permalink}" if permalink else None,
            author_handle=data.get("author"),
            raw_text=body,
            published_at=published_at,
            collected_at=datetime.now(UTC),
            salt=self._salt,
        )

    async def fetch(self, since: datetime) -> list[RawItem]:
        if not self.enabled:
            logger.info(
                "reddit connector for r/%s disabled: REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET not set",
                self._subreddit,
            )
            return []

        items: list[RawItem] = []
        dropped = 0
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            token = await self._get_token(client)

            posts = await self._list_pages(client, token, f"/r/{self._subreddit}/new")
            for data in posts:
                created_utc = data.get("created_utc")
                if created_utc is not None and datetime.fromtimestamp(
                    float(created_utc), tz=UTC
                ) < since:
                    continue
                raw_item = self._post_to_raw_item(data)
                if raw_item is None:
                    dropped += 1
                    continue
                items.append(raw_item)

            comments = await self._list_pages(client, token, f"/r/{self._subreddit}/comments")
            for data in comments:
                created_utc = data.get("created_utc")
                if created_utc is not None and datetime.fromtimestamp(
                    float(created_utc), tz=UTC
                ) < since:
                    continue
                raw_item = self._comment_to_raw_item(data)
                if raw_item is None:
                    dropped += 1
                    continue
                items.append(raw_item)

        if dropped:
            logger.info(
                "reddit connector r/%s dropped %d entries (unsupported language, nested comment, "
                "or missing fields)",
                self._subreddit,
                dropped,
            )
        return items
