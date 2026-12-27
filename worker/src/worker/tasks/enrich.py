"""Celery tasks for Phase B enrichment.

Registers:

- `worker.tasks.enrich_item(item_id: str)` — loads the `raw_items` row,
  enriches it with the real `enrichment.enricher.RealEnricher`, and upserts
  its `enrichments` row. Idempotent: running it twice leaves one row with
  the latest values (`ON CONFLICT (item_id) DO UPDATE`). A missing item is
  logged and the task returns `None`; it never raises, so it can't spin in a
  retry loop over a permanently-missing id.
- `worker.tasks.enrich_backfill(limit: int)` — finds `raw_items` rows with no
  `enrichments` row yet (oldest `published_at` first) and enriches them in
  batches.

Talks to Postgres directly via `enrichment.db`'s own engine/session, using
plain SQL (`sqlalchemy.text`) rather than an ORM mapping — `worker` and
`enrichment` deliberately have no dependency on `api`'s ORM models (see
docs/ENRICHMENT.md).

--- Phase E: story/signal detection ---
`enrich_item` gets one addition here: after upserting the enrichment, it
sends `worker.tasks.assign_story(item_id)` by name to the `stories` queue,
behind `STORY_ON_ENRICH` (default `true` — see `detection.config.Settings`).
Nothing else about Phase B's enrichment behaviour changes.
--- end Phase E: story/signal detection ---
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import UUID

from contracts.interfaces import Embedder
from contracts.models import EnrichedItem, RawItem
from detection.config import get_settings as get_detection_settings
from enrichment.db import create_scoped_sessionmaker
from enrichment.enricher import RealEnricher, build_embedder
from enrichment.geocoder import GazetteerGeocoder
from enrichment.toxicity import ToxicityClassifier, get_toxicity_classifier
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from worker.app import app

logger = logging.getLogger(__name__)

_BACKFILL_BATCH_SIZE = 25

# The embedder and toxicity classifier wrap plain (synchronous) ML models with
# no asyncio-loop-bound state, so — unlike the DB engine below — they're
# cheap to cache at module scope and expensive to reload: load each lazily,
# once per worker process, and reuse across every task invocation.
_embedder: Embedder | None = None
_toxicity_classifier: ToxicityClassifier | None = None


def _get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = build_embedder()
    return _embedder


def _get_toxicity_classifier() -> ToxicityClassifier:
    global _toxicity_classifier
    if _toxicity_classifier is None:
        _toxicity_classifier = get_toxicity_classifier()
    return _toxicity_classifier


async def _load_raw_item(session: AsyncSession, item_id: UUID) -> RawItem | None:
    result = await session.execute(
        text(
            "SELECT id, source_id, external_id, url, author_handle_hash, text, "
            "language, published_at, collected_at, content_hash "
            "FROM raw_items WHERE id = :id"
        ),
        {"id": item_id},
    )
    row = result.mappings().first()
    if row is None:
        return None
    return RawItem(
        id=row["id"],
        source_id=row["source_id"],
        external_id=row["external_id"],
        url=row["url"],
        author_handle_hash=row["author_handle_hash"],
        text=row["text"],
        language=row["language"],
        published_at=row["published_at"],
        collected_at=row["collected_at"],
        content_hash=row["content_hash"],
    )


async def _ids_missing_enrichment(session: AsyncSession, limit: int) -> list[UUID]:
    result = await session.execute(
        text(
            "SELECT r.id FROM raw_items r "
            "LEFT JOIN enrichments e ON e.item_id = r.id "
            "WHERE e.item_id IS NULL "
            "ORDER BY r.published_at ASC "
            "LIMIT :limit"
        ),
        {"limit": limit},
    )
    return [row[0] for row in result.all()]


async def _upsert_enrichment(session: AsyncSession, enriched: EnrichedItem) -> None:
    embedding_literal = "[" + ",".join(repr(float(x)) for x in enriched.embedding) + "]"
    params: dict[str, Any] = {
        "item_id": enriched.item_id,
        "embedding": embedding_literal,
        "places": json.dumps([p.model_dump(mode="json") for p in enriched.places]),
        "entities": json.dumps([e.model_dump(mode="json") for e in enriched.entities]),
        "inflammatory_score": enriched.inflammatory_score,
        "toxicity_score": enriched.toxicity_score,
        "model_versions": json.dumps(enriched.model_versions),
    }
    if enriched.location is not None:
        lon, lat = enriched.location
        location_sql = "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography"
        params["lon"] = lon
        params["lat"] = lat
    else:
        location_sql = "NULL"

    await session.execute(
        text(
            "INSERT INTO enrichments "
            "(item_id, embedding, places, location, entities, inflammatory_score, "
            "toxicity_score, model_versions) "
            "VALUES "
            "(:item_id, CAST(:embedding AS vector), CAST(:places AS jsonb), "
            f"{location_sql}, CAST(:entities AS jsonb), :inflammatory_score, "
            ":toxicity_score, CAST(:model_versions AS jsonb)) "
            "ON CONFLICT (item_id) DO UPDATE SET "
            "embedding = EXCLUDED.embedding, "
            "places = EXCLUDED.places, "
            "location = EXCLUDED.location, "
            "entities = EXCLUDED.entities, "
            "inflammatory_score = EXCLUDED.inflammatory_score, "
            "toxicity_score = EXCLUDED.toxicity_score, "
            "model_versions = EXCLUDED.model_versions"
        ),
        params,
    )
    await session.commit()


def _build_enricher(sessionmaker: async_sessionmaker[AsyncSession]) -> RealEnricher:
    return RealEnricher(
        embedder=_get_embedder(),
        geocoder=GazetteerGeocoder(session_factory=sessionmaker),
        toxicity_classifier=_get_toxicity_classifier(),
    )


def _send_assign_story_task(item_id: str) -> None:
    """Phase E hand-off: dispatched by name (not imported), same pattern
    `worker.tasks.ingest`'s `_send_enrich_tasks` uses for `enrich_item` —
    `worker.tasks.stories` is a separate module registered on this same app."""
    if not get_detection_settings().story_on_enrich:
        return
    app.send_task("worker.tasks.assign_story", args=[item_id], queue="stories")


async def _enrich_item_async(item_id: str) -> dict[str, Any] | None:
    try:
        parsed_id = UUID(item_id)
    except ValueError:
        logger.warning("enrich_item: %r is not a valid UUID, skipping", item_id)
        return None

    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            raw_item = await _load_raw_item(session, parsed_id)
            if raw_item is None:
                logger.info("enrich_item: raw_items row %s not found, skipping", item_id)
                return None
            enriched = await _build_enricher(sessionmaker).enrich(raw_item)
            await _upsert_enrichment(session, enriched)
        _send_assign_story_task(item_id)
        return {"item_id": str(enriched.item_id)}
    finally:
        await engine.dispose()


async def _enrich_backfill_async(limit: int) -> dict[str, Any]:
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            ids = await _ids_missing_enrichment(session, limit)

        enricher = _build_enricher(sessionmaker)
        processed = 0
        for batch_start in range(0, len(ids), _BACKFILL_BATCH_SIZE):
            batch_ids = ids[batch_start : batch_start + _BACKFILL_BATCH_SIZE]
            async with sessionmaker() as session:
                for item_id in batch_ids:
                    raw_item = await _load_raw_item(session, item_id)
                    if raw_item is None:
                        # Deleted between the id scan and this batch; skip, don't raise.
                        continue
                    enriched = await enricher.enrich(raw_item)
                    await _upsert_enrichment(session, enriched)
                    processed += 1
        return {"processed": processed, "requested_limit": limit}
    finally:
        await engine.dispose()


@app.task(name="worker.tasks.enrich_item")
def enrich_item(item_id: str) -> dict[str, Any] | None:
    return asyncio.run(_enrich_item_async(item_id))


@app.task(name="worker.tasks.enrich_backfill")
def enrich_backfill(limit: int = 200) -> dict[str, Any]:
    return asyncio.run(_enrich_backfill_async(limit))
