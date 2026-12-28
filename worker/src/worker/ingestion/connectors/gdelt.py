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
                # GDELT answers a malformed/rejected query with HTTP 200 and a
                # *plain-text* body (e.g. "Your query was too short or too
                # long.") rather than an error status or JSON — confirmed
                # live against the real DOC API (docs/DECISIONS.md PA2-0xx
                # GDELT entry). Logging the body itself (truncated) is the
                # difference between "0 items, nothing happening" and "this
                # specific query is rejected and needs fixing" — the latter
                # was previously indistinguishable from genuine emptiness.
                logger.warning(
                    "gdelt returned non-JSON content for query %r: %s",
                    self._query,
                    response.text[:200],
                )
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


# --- `make gdelt-probe`: one logged, rate-limit-respecting live query ---
#
# Diagnosis (docs/DECISIONS.md, Phase E2 carry-over fix): live against the
# real DOC API from this project's own CI/dev sandbox, the host itself is
# reachable (confirmed: a plain `query=gujarat` request returns real
# results), but **the exact query `config/sources.yaml`'s `gdelt:` (English)
# entry builds returns HTTP 200 with the plain-text body "Your query was too
# short or too long." instead of JSON** — this connector's existing non-JSON
# handling (above) already logs this (now including GDELT's own error text,
# this phase's fix) and returns `[]`, so Wave 2's "GDELT returned 0 items"
# was this exact response, correctly not crashing but silently
# indistinguishable from genuine emptiness until this log change. The
# sandbox used for this diagnosis also saw intermittent connection resets on
# the *same* host independent of the query (`ws_closed_mid_exchange` at the
# network layer, not a GDELT response) — consistent with this sandbox's
# documented network flakiness (PA2-004), not a permanent block. This probe
# lets the project owner re-run the exact same query from an environment
# with reliable network access and see GDELT's own response directly.
#
# The query itself (`config/sources.yaml`, not this file's owned path) looks
# like the likely cause: 13 OR'd place names AND 7 OR'd topic words is a long,
# complex boolean expression, and GDELT's query parser is known (from this
# probe and third-party reports) to reject overly long/complex queries with
# exactly this message. Recommended follow-up for whoever owns
# `config/sources.yaml`: split it into several shorter queries (e.g. one per
# 3-4 cities, or a places-only query plus a separate topics-only query) rather
# than one long conjunction.


async def _probe_once(gdelt_language: str = "en") -> None:
    import yaml

    from worker.config import get_settings as get_worker_settings
    from worker.ingestion.config import REPO_ROOT, get_ingestion_settings

    settings = get_ingestion_settings()
    worker_settings = get_worker_settings()
    sources_yaml = yaml.safe_load((REPO_ROOT / "config" / "sources.yaml").read_text())
    entries = sources_yaml.get("gdelt", [])
    entry = next((e for e in entries if e.get("gdelt_language") == gdelt_language), entries[0])
    query, language = entry["query"], entry["gdelt_language"]

    limiter = RedisRateLimiter(
        redis_url=worker_settings.redis_url,
        key="tremor:ratelimit:gdelt-probe",
        min_interval_seconds=settings.gdelt_min_interval_seconds,
    )
    connector = GdeltConnector(
        source_id=UUID(int=0),
        salt=settings.require_author_hash_salt(),
        query=query,
        gdelt_language=language,
        limiter=limiter,
        user_agent=f"tremor-ingestion-probe/0.1 (+{settings.ingestion_contact_url})",
    )
    print(f"gdelt-probe: query={query!r} language={language!r}")
    print(f"gdelt-probe: full query sent = {connector._full_query()!r}")
    since = datetime.now(UTC).replace(microsecond=0)
    from datetime import timedelta

    try:
        items = await connector.fetch(since - timedelta(days=7))
    except httpx.HTTPError as exc:
        print(
            f"gdelt-probe: request failed ({exc.__class__.__name__}: {exc}) — "
            "this can be transient network flakiness; wait a few seconds and retry "
            "(`make gdelt-probe`), or try again from an environment with reliable "
            "network access to api.gdeltproject.org."
        )
        return
    print(f"gdelt-probe: fetched {len(items)} item(s) (see logs above for any warning)")


if __name__ == "__main__":
    import asyncio
    import sys

    logging.basicConfig(level=logging.INFO)
    asyncio.run(_probe_once(sys.argv[1] if len(sys.argv) > 1 else "en"))
