"""`GdeltConnector`: GDELT DOC 2.0 API, no key required.

Article search over global news, filtered to India (`sourcecountry:IN`) and
to one of English/Hindi/Gujarati (`sourcelang:...`), with a query string built
from Gujarat district/city names plus configurable topic terms (see
`config/sources.yaml`'s `gdelt:` section and docs/INGESTION.md).

GDELT's DOC API returns article metadata only (title, url, domain, language,
seen date) — **never** the article body — so `text` is built from the title
alone; this connector never fetches the linked publisher page (see
docs/DECISIONS.md PA2-003 and the Phase A2 brief's "never fetch full
publisher pages" rule). Rate-limited to at most one request every 5 seconds,
shared across every Celery worker process via `ingestion.ratelimit.RedisRateLimiter`
(GDELT asks API users not to exceed this; there is no official per-key quota
like YouTube's to self-track against instead).

Satisfies `contracts.interfaces.Connector`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from contracts.models import Language, RawItem

from worker.ingestion.build import build_raw_item
from worker.ingestion.ratelimit import RedisRateLimiter

logger = logging.getLogger(__name__)

_DOC_API_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
_REQUEST_TIMEOUT = 20.0
_MAX_RECORDS = 250
_SEEN_DATE_FORMAT = "%Y%m%d%H%M%SZ"

# GDELT's `language` field is the article's full (English) language name, not
# an ISO code. Only the three this project cares about map to a supported
# `Language`; everything else (GDELT covers 65+ languages) is dropped.
_GDELT_LANGUAGE_TO_CONTRACT: dict[str, Language] = {
    "english": "en",
    "hindi": "hi",
    "gujarati": "gu",
}

# The query-language-operator spelling GDELT expects (full name, lower case),
# keyed by the same contract `Language` codes `config/sources.yaml` uses for
# `language_hint`/`gdelt_language`, so a source config only has to say "hi"
# once rather than also know GDELT's own operator spelling.
_CONTRACT_LANGUAGE_TO_GDELT_QUERY_OPERATOR: dict[str, str] = {
    "en": "english",
    "hi": "hindi",
    "gu": "gujarati",
}


def _map_gdelt_language(name: str | None) -> Language | None:
    if not name:
        return None
    return _GDELT_LANGUAGE_TO_CONTRACT.get(name.strip().lower())


def _parse_seen_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, _SEEN_DATE_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


class GdeltConnector:
    """Fetches recent India-sourced articles matching one configured query."""

    def __init__(
        self,
        *,
        source_id: UUID,
        salt: str,
        query: str,
        gdelt_language: str,
        limiter: RedisRateLimiter,
        user_agent: str,
        timeout: float = _REQUEST_TIMEOUT,
        max_records: int = _MAX_RECORDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._source_id = source_id
        self._salt = salt
        self._query = query
        self._gdelt_language = gdelt_language
        self._limiter = limiter
        self._user_agent = user_agent
        self._timeout = timeout
        self._max_records = max_records
        # Test-only hook: a hand-made httpx.MockTransport, never used in production.
        self._transport = transport

    def _full_query(self) -> str:
        operator = _CONTRACT_LANGUAGE_TO_GDELT_QUERY_OPERATOR.get(
            self._gdelt_language.strip().lower(), self._gdelt_language.strip().lower()
        )
        return f"{self._query} sourcecountry:IN sourcelang:{operator}"

    def _article_to_raw_item(self, article: dict[str, Any]) -> RawItem | None:
        language = _map_gdelt_language(article.get("language"))
        if language is None:
            return None
        title = article.get("title") or ""
        url = article.get("url")
        if not title or not url:
            return None
        published_at = _parse_seen_date(article.get("seendate")) or datetime.now(UTC)
        return build_raw_item(
            source_id=self._source_id,
            # GDELT has no stable per-article id; the article URL is the
            # natural unique key (mirrors RssConnector using `link` when an
            # entry has no `id`/`guid`).
            external_id=str(url),
            url=str(url),
            author_handle=None,
            raw_text=title,
            published_at=published_at,
            collected_at=datetime.now(UTC),
            salt=self._salt,
            language_override=language,
        )

    async def fetch(self, since: datetime) -> list[RawItem]:
        await self._limiter.wait()

        params = {
            "query": self._full_query(),
            "mode": "ArtList",
            "format": "json",
            "maxrecords": str(self._max_records),
            "sort": "DateDesc",
            "startdatetime": since.astimezone(UTC).strftime("%Y%m%d%H%M%S"),
        }
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            response = await client.get(
                _DOC_API_URL, params=params, headers={"User-Agent": self._user_agent}
            )
            if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
                logger.warning("gdelt rate-limited this cycle's request; stopping")
            response.raise_for_status()

            try:
                payload = response.json()
            except ValueError:
                logger.warning("gdelt returned non-JSON content for query %r", self._query)
                return []

        articles = payload.get("articles") or []
        items: list[RawItem] = []
        dropped = 0
        for article in articles:
            if not isinstance(article, dict):
                dropped += 1
                continue
            published_at = _parse_seen_date(article.get("seendate"))
            if published_at is not None and published_at < since:
                continue
            raw_item = self._article_to_raw_item(article)
            if raw_item is None:
                dropped += 1
                continue
            items.append(raw_item)

        if dropped:
            logger.info(
                "gdelt connector (query=%r) dropped %d articles (unsupported language or "
                "missing fields)",
                self._query,
                dropped,
            )
        return items
