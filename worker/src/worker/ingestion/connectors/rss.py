"""`RssConnector`: `feedparser` + `httpx`, conditional GET, per-feed timeout.

Satisfies `contracts.interfaces.Connector`. One instance per configured feed
(`sources.url`); `worker/src/worker/tasks/ingest.py` constructs one per
`ingest_source` call, passing the ETag/Last-Modified it last stored in
`sources.config`, and reads `.etag` / `.last_modified` back afterwards to
persist them for the next cycle.
"""

from __future__ import annotations

import calendar
import logging
from datetime import UTC, datetime
from time import struct_time
from uuid import UUID

import feedparser
import httpx
from contracts.models import RawItem

from worker.ingestion.build import build_raw_item

logger = logging.getLogger(__name__)

_FEED_TIMEOUT_SECONDS = 15.0


def _struct_time_to_utc(value: struct_time | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(calendar.timegm(value), tz=UTC)


class RssConnector:
    """Fetches new entries from one RSS/Atom feed since a given time."""

    def __init__(
        self,
        *,
        source_id: UUID,
        feed_url: str,
        salt: str,
        etag: str | None = None,
        last_modified: str | None = None,
        timeout: float = _FEED_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
        strip_title_suffix: bool = False,
    ) -> None:
        self._source_id = source_id
        self._feed_url = feed_url
        self._salt = salt
        self._timeout = timeout
        # Test-only hook: a hand-made httpx.MockTransport, never used in production.
        self._transport = transport
        # Read before fetch(); refreshed by fetch() for the caller to persist
        # back into `sources.config` (conditional GET state).
        self.etag = etag
        self.last_modified = last_modified
        self.not_modified = False
        # --- Phase A2 --- per-source opt-in (`config.clean_google_news_titles`
        # in config/sources.yaml), default False so every existing feed's
        # behaviour is exactly unchanged: Google News RSS titles are always
        # "<headline> - <Publisher Name>"; stripping that suffix would
        # silently mangle a title with a genuine " - " in it for any other
        # feed, so this only ever runs where a source has opted in. See
        # docs/DECISIONS.md PA2-007.
        self._strip_title_suffix = strip_title_suffix

    async def fetch(self, since: datetime) -> list[RawItem]:
        headers: dict[str, str] = {}
        if self.etag:
            headers["If-None-Match"] = self.etag
        if self.last_modified:
            headers["If-Modified-Since"] = self.last_modified

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport, follow_redirects=True
            ) as client:
                response = await client.get(self._feed_url, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("rss fetch failed for %s: %s", self._feed_url, exc)
            raise

        if response.status_code == httpx.codes.NOT_MODIFIED:
            self.not_modified = True
            return []
        response.raise_for_status()

        self.etag = response.headers.get("ETag", self.etag)
        self.last_modified = response.headers.get("Last-Modified", self.last_modified)

        parsed = feedparser.parse(response.content)
        if parsed.bozo and not parsed.entries:
            logger.warning(
                "rss feed %s parsed with no entries (bozo=%s): %s",
                self._feed_url,
                parsed.bozo,
                getattr(parsed, "bozo_exception", None),
            )

        items: list[RawItem] = []
        dropped = 0
        for entry in parsed.entries:
            published_at = (
                _struct_time_to_utc(entry.get("published_parsed"))
                or _struct_time_to_utc(entry.get("updated_parsed"))
                or datetime.now(UTC)
            )
            if published_at < since:
                continue

            external_id = entry.get("id") or entry.get("link")
            if not external_id:
                dropped += 1
                continue
            title = entry.get("title", "")
            if self._strip_title_suffix and " - " in title:
                # Google News RSS always appends " - <Publisher Name>" to the
                # headline; split on the *last* " - " since a genuine headline
                # can itself contain a hyphenated clause.
                title = title.rsplit(" - ", 1)[0].strip()
            summary = entry.get("summary", "") or entry.get("description", "")
            raw_text = f"{title}\n{summary}".strip()
            if not raw_text:
                dropped += 1
                continue

            raw_item = build_raw_item(
                source_id=self._source_id,
                external_id=str(external_id),
                url=entry.get("link"),
                # RSS entries almost never carry a per-post author identity; most
                # feeds have none at all, so there is nothing to hash/strip here.
                author_handle=entry.get("author"),
                raw_text=raw_text,
                published_at=published_at,
                collected_at=datetime.now(UTC),
                salt=self._salt,
            )
            if raw_item is None:
                dropped += 1
                continue
            items.append(raw_item)

        if dropped:
            logger.info(
                "rss connector %s dropped %d entries (unsupported language or missing fields)",
                self._feed_url,
                dropped,
            )
        return items
