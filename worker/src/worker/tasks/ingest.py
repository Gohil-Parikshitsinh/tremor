"""Phase A's Celery tasks: per-source polling, fan-out, and the fixture demo cycle.

`worker.tasks.ingest_all` (run by Celery beat every `INGEST_INTERVAL_MINUTES`,
see `worker/src/worker/app.py`'s Phase A section) fans out one
`worker.tasks.ingest_source(source_id)` per active source. Each source's
history is isolated: one source erroring never stops another, and transient
errors (network/HTTP) are retried with exponential backoff up to 3 times
before the source's `last_error` is recorded and the cycle moves on.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from contracts.interfaces import Connector

from worker.app import app
from worker.config import get_settings as get_worker_settings
from worker.ingestion import store
from worker.ingestion.config import get_ingestion_settings
from worker.ingestion.connectors.bluesky import BlueskyAuthError, BlueskyConnector
from worker.ingestion.connectors.fixture import FixtureConnector, fixture_source_keys
from worker.ingestion.connectors.gdelt import GdeltConnector
from worker.ingestion.connectors.reddit import RedditAuthError, RedditConnector
from worker.ingestion.connectors.reference import ReferenceFeedConnector
from worker.ingestion.connectors.rss import RssConnector
from worker.ingestion.connectors.telegram import TelegramConnector
from worker.ingestion.connectors.youtube import YouTubeAuthError, YouTubeConnector
from worker.ingestion.quota import DailyQuota
from worker.ingestion.ratelimit import RedisRateLimiter

logger = logging.getLogger(__name__)

# --- Phase A2 --- one shared GDELT rate limiter key per process (its state
# lives in Redis, not here, so it's shared across worker processes too).
_GDELT_RATE_LIMIT_KEY = "tremor:ratelimit:gdelt"
# --- end Phase A2 ---

_BACKFILL_WINDOW = timedelta(hours=48)
_MAX_RETRIES = 3

# One process-wide quota tracker: every youtube source in this worker process
# shares the same daily budget (`YOUTUBE_DAILY_QUOTA_LIMIT`), since that's how
# Google's API key quota actually works (per-project, not per-source).
_youtube_quota: DailyQuota | None = None


def _get_youtube_quota() -> DailyQuota:
    global _youtube_quota
    if _youtube_quota is None:
        _youtube_quota = DailyQuota(daily_limit=get_ingestion_settings().youtube_daily_quota_limit)
    return _youtube_quota


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


_TRANSIENT_EXCEPTIONS = (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError)


def _build_connector(source_row: Any, settings: Any) -> Connector | ReferenceFeedConnector | None:
    # `ReferenceFeedConnector` doesn't satisfy `contracts.interfaces.Connector`
    # (its `fetch()` returns `list[store.ReferenceArticleRecord]`, not
    # `list[RawItem]`) by design — see docs/DECISIONS.md PA2-006 — hence the
    # explicit union return type here instead of just `Connector | None`.
    source_type = source_row.type
    config: dict[str, Any] = source_row.config or {}
    salt = settings.require_author_hash_salt()

    if source_type == "rss":
        if not source_row.url:
            return None
        # --- Phase A2 --- fact-checker/official-source feeds are marked by
        # `config.role: "reference"` (not a new SourceType — see
        # worker/src/worker/ingestion/connectors/reference.py's own
        # docstring); everything else is the existing RssConnector path,
        # unchanged, optionally with Google News's title-suffix cleanup flag.
        if config.get("role") == "reference":
            return ReferenceFeedConnector(
                source_id=source_row.id,
                feed_url=source_row.url,
                etag=config.get("etag"),
                last_modified=config.get("last_modified"),
                user_agent=f"tremor-ingestion/0.1 (+{settings.ingestion_contact_url})",
            )
        return RssConnector(
            source_id=source_row.id,
            feed_url=source_row.url,
            salt=salt,
            etag=config.get("etag"),
            last_modified=config.get("last_modified"),
            strip_title_suffix=bool(config.get("clean_google_news_titles")),
        )
        # --- end Phase A2 ---
    # --- Phase A2 ---
    if source_type == "gdelt":
        query = config.get("query")
        gdelt_language = config.get("gdelt_language")
        if not query or not gdelt_language:
            return None
        worker_settings = get_worker_settings()
        return GdeltConnector(
            source_id=source_row.id,
            salt=salt,
            query=query,
            gdelt_language=gdelt_language,
            limiter=RedisRateLimiter(
                redis_url=worker_settings.redis_url,
                key=_GDELT_RATE_LIMIT_KEY,
                min_interval_seconds=settings.gdelt_min_interval_seconds,
            ),
            user_agent=f"tremor-ingestion/0.1 (+{settings.ingestion_contact_url})",
        )
    if source_type == "bluesky":
        actor = config.get("actor")
        search_query = config.get("search_query")
        if not actor and not search_query:
            return None
        return BlueskyConnector(
            source_id=source_row.id,
            salt=salt,
            actor=actor,
            search_query=search_query,
            handle=settings.bluesky_handle,
            app_password=settings.bluesky_app_password,
        )
    # --- end Phase A2 ---
    if source_type == "reddit":
        subreddit = config.get("subreddit") or source_row.handle
        if not subreddit:
            return None
        return RedditConnector(
            source_id=source_row.id,
            subreddit=subreddit,
            salt=salt,
            client_id=settings.reddit_client_id,
            client_secret=settings.reddit_client_secret,
            user_agent=settings.reddit_user_agent,
        )
    if source_type == "youtube":
        channel_id = config.get("channel_id")
        query = config.get("query")
        if not channel_id and not query:
            return None
        return YouTubeConnector(
            source_id=source_row.id,
            salt=salt,
            api_key=settings.youtube_api_key,
            channel_id=channel_id,
            query=query,
            quota=_get_youtube_quota(),
        )
    if source_type == "telegram":
        channel = config.get("channel") or source_row.handle
        if not channel:
            return None
        return TelegramConnector(
            source_id=source_row.id,
            channel=channel,
            salt=salt,
            api_id=settings.telegram_api_id,
            api_hash=settings.telegram_api_hash,
            session_string=settings.telegram_session_string,
        )
    logger.warning("unknown source type %r for source %s", source_type, source_row.id)
    return None


def _send_enrich_tasks(new_ids: list[UUID]) -> None:
    settings = get_ingestion_settings()
    if not settings.enrich_on_ingest:
        return
    for item_id in new_ids:
        app.send_task("worker.tasks.enrich_item", args=[str(item_id)])


async def _ingest_source_async(source_id: UUID) -> dict[str, Any]:
    settings = get_ingestion_settings()
    async with store.session_scope() as session:
        source_row = await store.get_source(session, source_id)
        if source_row is None:
            return {"source_id": str(source_id), "error": "source not found"}
        if not source_row.active:
            return {"source_id": str(source_id), "skipped": "inactive"}

        connector = _build_connector(source_row, settings)
        if connector is None:
            await store.update_source_fetch_state(
                session, source_id, last_error="source is missing required config fields"
            )
            await session.commit()
            return {"source_id": str(source_id), "error": "missing config"}

        since = source_row.last_fetched_at or (datetime.now(UTC) - _BACKFILL_WINDOW)

        # --- Phase A2 --- fact-checker/official-source feeds are evidence
        # for the future verification agents, never content for story/signal
        # detection: they go to `reference_articles`, never `raw_items`, and
        # are never handed off to `worker.tasks.enrich_item` (see
        # docs/CONTRACTS.md and ingestion/connectors/reference.py). Branching
        # on `isinstance(connector, ...)` before calling `.fetch()` (rather
        # than after) lets each branch's `.fetch()` call keep its own
        # precise return type (`list[ReferenceArticleRecord]` vs.
        # `list[RawItem]`) instead of a union neither insert function accepts.
        is_reference = isinstance(connector, ReferenceFeedConnector)
        if isinstance(connector, ReferenceFeedConnector):
            reference_items = await connector.fetch(since)
            new_ids = await store.insert_reference_articles(session, reference_items)
            fetched_count = len(reference_items)
        else:
            raw_items = await connector.fetch(since)
            new_ids = await store.insert_raw_items(session, raw_items)
            fetched_count = len(raw_items)
        # --- end Phase A2 ---

        config_update: dict[str, Any] | None = None
        if isinstance(connector, (RssConnector, ReferenceFeedConnector)):
            config_update = {
                **(source_row.config or {}),
                "etag": connector.etag,
                "last_modified": connector.last_modified,
            }

        await store.update_source_fetch_state(
            session,
            source_id,
            last_fetched_at=datetime.now(UTC),
            last_error=None,
            config=config_update,
        )
        await session.commit()

    if not is_reference:
        _send_enrich_tasks(new_ids)
    return {"source_id": str(source_id), "fetched": fetched_count, "inserted": len(new_ids)}


@app.task(
    name="worker.tasks.ingest_source",
    bind=True,
    max_retries=_MAX_RETRIES,
    acks_late=True,
)
def ingest_source(self: Any, source_id: str) -> dict[str, Any]:
    """Fetch one source since its `last_fetched_at`, store new items, enrich them.

    Isolated from every other source: a failure here never raises past this
    task (it's recorded as the source's `last_error`), except for a *transient*
    network error, which is retried with exponential backoff up to
    `_MAX_RETRIES` times before falling back to recording the error.
    """
    try:
        return _run(_ingest_source_async(UUID(source_id)))
    except _TRANSIENT_EXCEPTIONS as exc:
        if self.request.retries < _MAX_RETRIES:
            logger.warning(
                "transient error ingesting source %s (attempt %d/%d), retrying: %s",
                source_id,
                self.request.retries + 1,
                _MAX_RETRIES,
                exc,
            )
            raise self.retry(exc=exc, countdown=2**self.request.retries) from exc
        logger.error(
            "source %s still failing after %d retries: %s", source_id, _MAX_RETRIES, exc
        )
        return _run(_record_source_error(UUID(source_id), str(exc)))
    except (RedditAuthError, YouTubeAuthError, BlueskyAuthError, ValueError) as exc:
        logger.error("ingest_source(%s) failed: %s", source_id, exc)
        return _run(_record_source_error(UUID(source_id), str(exc)))
    except Exception as exc:  # noqa: BLE001 - isolate this source, never crash the fan-out
        logger.exception("ingest_source(%s) failed unexpectedly", source_id)
        return _run(_record_source_error(UUID(source_id), str(exc)))


async def _record_source_error(source_id: UUID, message: str) -> dict[str, Any]:
    async with store.session_scope() as session:
        await store.update_source_fetch_state(session, source_id, last_error=message)
        await session.commit()
    return {"source_id": str(source_id), "error": message}


async def _list_active_source_ids() -> list[UUID]:
    async with store.session_scope() as session:
        rows = await store.list_active_sources(session)
        return [row.id for row in rows]


@app.task(name="worker.tasks.ingest_all")
def ingest_all() -> dict[str, Any]:
    """Fan out one `ingest_source` task per active source. Run by Celery beat."""
    source_ids = _run(_list_active_source_ids())
    for source_id in source_ids:
        ingest_source.delay(str(source_id))
    return {"fanned_out": len(source_ids)}


async def _ingest_fixtures_async(path: str | None) -> dict[str, Any]:
    settings = get_ingestion_settings()
    fixture_path = path or settings.fixture_items_path
    salt = settings.require_author_hash_salt()

    async with store.session_scope() as session:
        for source_type, source_name in fixture_source_keys(fixture_path):
            await store.upsert_source(
                session, source_type=source_type, name=source_name, config={}
            )
        await session.commit()

        connector = FixtureConnector(path=fixture_path, salt=salt)
        since = datetime(1970, 1, 1, tzinfo=UTC)
        items = await connector.fetch(since)
        new_ids = await store.insert_raw_items(session, items)
        await session.commit()

    _send_enrich_tasks(new_ids)
    return {"fetched": len(items), "inserted": len(new_ids)}


@app.task(name="worker.tasks.ingest_fixtures_cycle")
def ingest_fixtures_cycle(path: str | None = None) -> dict[str, Any]:
    """`make ingest-fixtures`: replay the synthetic dataset through the real pipeline."""
    return _run(_ingest_fixtures_async(path))
