"""`ReferenceFeedConnector`: RSS from Indian fact-checkers and official
sources (Alt News, BOOM, Factly, PIB Fact Check / PIB Gujarat releases, ...).

These are **evidence for the future verification agents, never content for
story/signal detection**: this connector writes straight to
`reference_articles` (`worker.ingestion.store.insert_reference_articles`),
never `raw_items`, and `worker.tasks.ingest._ingest_source_async` never hands
its output to `worker.tasks.enrich_item` (see
`worker/src/worker/tasks/ingest.py`'s Phase A2 section and
docs/CONTRACTS.md). A reference-feed source is configured exactly like any
other RSS source (`source_type: rss`, a feed URL), marked by
`config.role: "reference"` — not a new `SourceType` (the brief's one
permitted contract change is `gdelt`/`bluesky` only).

Reuses the same shared building blocks every other connector uses
(`normalise_text`, `detect_language`, `compute_content_hash`) rather than
duplicating them, but does not go through `build.build_raw_item` (that
produces a `contracts.models.RawItem`, the wrong shape for a reference
article — see docs/DECISIONS.md PA2-006). `language` is nullable here:
unlike `RawItem`, an article whose language `detect_language` can't place is
still kept (it's reference evidence, not something to drop), just with
`language=None`.
"""

from __future__ import annotations

import calendar
import logging
from datetime import UTC, datetime
from time import struct_time
from uuid import UUID, uuid4

import feedparser
import httpx

from worker.ingestion.hashing import compute_content_hash
from worker.ingestion.language import detect_language
from worker.ingestion.store import ReferenceArticleRecord
from worker.ingestion.text import normalise_text

logger = logging.getLogger(__name__)

_FEED_TIMEOUT_SECONDS = 15.0


def _struct_time_to_utc(value: struct_time | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(calendar.timegm(value), tz=UTC)


class ReferenceFeedConnector:
    """Fetches new entries from one fact-checker/official-source RSS feed."""

    def __init__(
        self,
        *,
        source_id: UUID,
        feed_url: str,
        etag: str | None = None,
        last_modified: str | None = None,
        timeout: float = _FEED_TIMEOUT_SECONDS,
        user_agent: str = "tremor-ingestion/0.1",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._source_id = source_id
        self._feed_url = feed_url
        self._timeout = timeout
        self._user_agent = user_agent
        self._transport = transport
        # Read before fetch(); refreshed by fetch() for the caller to persist
        # back into `sources.config` (conditional GET state) — same contract
        # as RssConnector's own etag/last_modified attributes.
        self.etag = etag
        self.last_modified = last_modified
        self.not_modified = False

    async def fetch(self, since: datetime) -> list[ReferenceArticleRecord]:
        # A descriptive User-Agent with a real contact URL (this phase's
        # "respect each provider" rule): several fact-checker sites' WAFs
        # 403 a generic library User-Agent outright — confirmed live during
        # this phase's own verification (docs/DECISIONS.md PA2-010).
        headers: dict[str, str] = {"User-Agent": self._user_agent}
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
            logger.warning("reference feed fetch failed for %s: %s", self._feed_url, exc)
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
                "reference feed %s parsed with no entries (bozo=%s): %s",
                self._feed_url,
                parsed.bozo,
                getattr(parsed, "bozo_exception", None),
            )

        items: list[ReferenceArticleRecord] = []
        dropped = 0
        for entry in parsed.entries:
            published_at = (
                _struct_time_to_utc(entry.get("published_parsed"))
                or _struct_time_to_utc(entry.get("updated_parsed"))
                or datetime.now(UTC)
            )
            if published_at < since:
                continue

            url = entry.get("link")
            title = normalise_text(entry.get("title", ""))
            summary_raw = entry.get("summary", "") or entry.get("description", "")
            summary = normalise_text(summary_raw) or None
            if not url or not title:
                dropped += 1
                continue

            language = detect_language(f"{title}\n{summary or ''}".strip())
            content_hash = compute_content_hash(f"{title}\n{summary or ''}")

            items.append(
                ReferenceArticleRecord(
                    id=uuid4(),
                    source_id=self._source_id,
                    url=str(url),
                    title=title,
                    summary=summary,
                    language=language,
                    published_at=published_at,
                    collected_at=datetime.now(UTC),
                    content_hash=content_hash,
                    claims=[],
                )
            )

        if dropped:
            logger.info(
                "reference feed connector %s dropped %d entries (missing title/link)",
                self._feed_url,
                dropped,
            )
        return items
