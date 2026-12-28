"""Celery tasks for Phase E: real story/signal detection.

Registers:

- `worker.tasks.assign_story(item_id: str)` — assigns an enriched item to a
  new or existing `Story` via `detection.stories.EmbeddingStoryDetector`,
  then debounces a `worker.tasks.detect_signals(story_id)` dispatch. Runs on
  the dedicated `stories` queue, consumed with Celery concurrency 1 (see
  `docker-compose.yml`'s `worker-stories` service) *and* takes a Postgres
  advisory transaction lock around the whole assignment, so two workers can
  never create two stories for the same event even if the queue is ever
  misconfigured to more than one consumer.
- `worker.tasks.detect_signals(story_id: str)` — runs
  `detection.signals.WindowSignalDetector` for one story, upserts its
  signals (idempotent via the unique index from migration
  `423c66eaf4b3`), and sends `worker.tasks.verify_story(story_id)` once the
  story's escalation score crosses `VERIFY_THRESHOLD` (gated by
  `VERIFY_ON_SIGNAL`, off by default).
- `worker.tasks.detect_signals_all()` — beat task, re-checks every story
  whose `last_seen` is within `STORY_ACTIVE_HOURS`.
- `worker.tasks.stories_backfill(limit: int)` — assigns enriched items with
  no story yet, oldest `published_at` first.
- `worker.tasks.merge_stories()` — beat task, merges active stories whose
  centroids are near-duplicates (see `_merge_stories_async`).

Talks to Postgres directly via `enrichment.db`'s engine/session (plain SQL,
no `api` ORM dependency — the same pattern `worker.tasks.enrich` uses) and to
Redis directly for the signal-detection debounce key.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from contracts.models import EnrichedItem, Entity, Place, RawItem, Signal, Story
from detection._math import cosine_similarity
from detection.config import Settings, get_settings
from detection.escalation import compute_escalation_score, should_send_verify
from detection.signals import WindowSignalDetector
from detection.stories import EmbeddingStoryDetector, merge_keeps_cohesion, recompute_title_summary
from enrichment.db import create_scoped_sessionmaker
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app import app

logger = logging.getLogger(__name__)

# A single fixed advisory-lock key: every story assignment across the whole
# system serializes on it. Cheap (assignment is a handful of small queries)
# and simplest-correct; see docs/DETECTION.md "Concurrency".
_ASSIGNMENT_LOCK_KEY = "tremor:story-assignment"


async def _load_raw_item(session: AsyncSession, item_id: UUID) -> RawItem | None:
    """Deliberately duplicated from `worker.tasks.enrich._load_raw_item`
    (same query) rather than imported: importing across these two task
    modules created a real circular-import hazard (`worker.tasks.stories`
    importing from `worker.tasks.enrich`, which imports `worker.app`, which
    imports `worker.tasks.stories`) that only broke when `worker.tasks.enrich`
    happened to be the first of the two imported — found while running a
    manual backfill check; see this phase's final report, "Not verified"."""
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


def _parse_vector(text_value: str) -> list[float]:
    stripped = text_value.strip("[]")
    if not stripped:
        return []
    return [float(x) for x in stripped.split(",")]


def _location_sql(location: tuple[float, float] | None, params: dict[str, Any], prefix: str) -> str:
    if location is None:
        return "NULL"
    lon, lat = location
    params[f"{prefix}_lon"] = lon
    params[f"{prefix}_lat"] = lat
    return f"ST_SetSRID(ST_MakePoint(:{prefix}_lon, :{prefix}_lat), 4326)::geography"


async def _load_enrichment(session: AsyncSession, item_id: UUID) -> EnrichedItem | None:
    result = await session.execute(
        text(
            "SELECT item_id, embedding::text AS embedding_text, places, entities, "
            "inflammatory_score, toxicity_score, model_versions, "
            "ST_X(location::geometry) AS loc_lon, ST_Y(location::geometry) AS loc_lat "
            "FROM enrichments WHERE item_id = :id"
        ),
        {"id": item_id},
    )
    row = result.mappings().first()
    if row is None:
        return None
    location = (row["loc_lon"], row["loc_lat"]) if row["loc_lon"] is not None else None
    return EnrichedItem(
        item_id=row["item_id"],
        embedding=_parse_vector(row["embedding_text"]),
        places=[Place(**p) for p in row["places"]],
        location=location,
        entities=[Entity(**e) for e in row["entities"]],
        inflammatory_score=row["inflammatory_score"],
        toxicity_score=row["toxicity_score"],
        model_versions=row["model_versions"],
    )


def _story_from_row(row: Any) -> Story:
    area = (row["area_lon"], row["area_lat"]) if row["area_lon"] is not None else None
    return Story(
        id=row["id"],
        title=row["title"],
        summary=row["summary"],
        centroid=_parse_vector(row["centroid_text"]),
        area=area,
        district=row["district"],
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        item_count=row["item_count"],
    )


_STORY_SELECT_COLUMNS = (
    "id, title, summary, centroid::text AS centroid_text, "
    "ST_X(area::geometry) AS area_lon, ST_Y(area::geometry) AS area_lat, "
    "district, first_seen, last_seen, item_count"
)


async def _fetch_candidate_stories(
    session: AsyncSession, embedding: list[float], published_at: datetime, settings: Settings
) -> list[Story]:
    active_since = published_at - timedelta(hours=settings.story_active_hours)
    embedding_literal = "[" + ",".join(repr(float(x)) for x in embedding) + "]"
    result = await session.execute(
        text(
            f"SELECT {_STORY_SELECT_COLUMNS} FROM stories "
            "WHERE last_seen >= :active_since "
            "ORDER BY centroid <=> CAST(:query_vec AS vector) "
            "LIMIT :k"
        ),
        {
            "active_since": active_since,
            "query_vec": embedding_literal,
            "k": settings.story_candidates,
        },
    )
    return [_story_from_row(row) for row in result.mappings().all()]


async def _insert_new_story(session: AsyncSession, story: Story) -> None:
    params: dict[str, Any] = {
        "id": story.id,
        "title": story.title,
        "summary": story.summary,
        "centroid": "[" + ",".join(repr(float(x)) for x in story.centroid) + "]",
        "district": story.district,
        "first_seen": story.first_seen,
        "last_seen": story.last_seen,
        "item_count": story.item_count,
    }
    area_sql = _location_sql(story.area, params, "area")
    await session.execute(
        text(
            "INSERT INTO stories (id, title, summary, centroid, area, district, "
            "first_seen, last_seen, item_count) VALUES "
            f"(:id, :title, :summary, CAST(:centroid AS vector), {area_sql}, :district, "
            ":first_seen, :last_seen, :item_count)"
        ),
        params,
    )


async def _update_joined_story(session: AsyncSession, story: Story) -> None:
    params: dict[str, Any] = {
        "id": story.id,
        "centroid": "[" + ",".join(repr(float(x)) for x in story.centroid) + "]",
        "first_seen": story.first_seen,
        "last_seen": story.last_seen,
        "item_count": story.item_count,
    }
    area_sql = _location_sql(story.area, params, "area")
    await session.execute(
        text(
            "UPDATE stories SET centroid = CAST(:centroid AS vector), area = "
            f"{area_sql}, item_count = :item_count, first_seen = :first_seen, "
            "last_seen = :last_seen WHERE id = :id"
        ),
        params,
    )


async def _update_story_title(
    session: AsyncSession, story_id: UUID, title: str, summary: str
) -> None:
    await session.execute(
        text("UPDATE stories SET title = :title, summary = :summary WHERE id = :id"),
        {"id": story_id, "title": title, "summary": summary},
    )


async def _link_story_item(session: AsyncSession, story_id: UUID, item_id: UUID) -> None:
    await session.execute(
        text(
            "INSERT INTO story_items (story_id, item_id) VALUES (:story_id, :item_id) "
            "ON CONFLICT (story_id, item_id) DO NOTHING"
        ),
        {"story_id": story_id, "item_id": item_id},
    )


async def _fetch_story_members(
    session: AsyncSession, story_id: UUID
) -> list[tuple[str, list[float]]]:
    result = await session.execute(
        text(
            "SELECT r.text AS raw_text, e.embedding::text AS embedding_text "
            "FROM story_items si "
            "JOIN raw_items r ON r.id = si.item_id "
            "JOIN enrichments e ON e.item_id = si.item_id "
            "WHERE si.story_id = :story_id"
        ),
        {"story_id": story_id},
    )
    return [
        (row["raw_text"], _parse_vector(row["embedding_text"])) for row in result.mappings().all()
    ]


async def _fetch_story_enriched_items(
    session: AsyncSession, story_id: UUID
) -> tuple[list[EnrichedItem], dict[UUID, datetime]]:
    result = await session.execute(
        text(
            "SELECT e.item_id, e.embedding::text AS embedding_text, e.places, e.entities, "
            "e.inflammatory_score, e.toxicity_score, e.model_versions, "
            "ST_X(e.location::geometry) AS loc_lon, ST_Y(e.location::geometry) AS loc_lat, "
            "r.published_at "
            "FROM story_items si "
            "JOIN enrichments e ON e.item_id = si.item_id "
            "JOIN raw_items r ON r.id = si.item_id "
            "WHERE si.story_id = :story_id"
        ),
        {"story_id": story_id},
    )
    items: list[EnrichedItem] = []
    published_at: dict[UUID, datetime] = {}
    for row in result.mappings().all():
        location = (row["loc_lon"], row["loc_lat"]) if row["loc_lon"] is not None else None
        item = EnrichedItem(
            item_id=row["item_id"],
            embedding=_parse_vector(row["embedding_text"]),
            places=[Place(**p) for p in row["places"]],
            location=location,
            entities=[Entity(**e) for e in row["entities"]],
            inflammatory_score=row["inflammatory_score"],
            toxicity_score=row["toxicity_score"],
            model_versions=row["model_versions"],
        )
        items.append(item)
        published_at[item.item_id] = row["published_at"]
    return items, published_at


async def _fetch_author_keys(
    session: AsyncSession, story_id: UUID
) -> dict[UUID, str]:
    """Per-item distinct-author identity (docs/DECISIONS.md PE2-002):
    `author_handle_hash` when present, else `source:{source_id}` (a news
    feed with no author hash still counts as one distinct "author" per
    outlet, not one per article)."""
    result = await session.execute(
        text(
            "SELECT r.id AS item_id, r.author_handle_hash, r.source_id "
            "FROM story_items si JOIN raw_items r ON r.id = si.item_id "
            "WHERE si.story_id = :story_id"
        ),
        {"story_id": story_id},
    )
    keys: dict[UUID, str] = {}
    for row in result.mappings().all():
        keys[row["item_id"]] = row["author_handle_hash"] or f"source:{row['source_id']}"
    return keys


async def _fetch_district_baseline_rate(
    session: AsyncSession, district: str | None, now: datetime
) -> float | None:
    """Items/hour posted from `district` over the last 7 days (mentions via
    `enrichments.places`), used as the spike baseline for a young story."""
    if district is None:
        return None
    lookback_start = now - timedelta(days=7)
    result = await session.execute(
        text(
            "SELECT count(*) FROM raw_items r JOIN enrichments e ON e.item_id = r.id "
            "WHERE r.published_at >= :start AND r.published_at <= :end "
            "AND EXISTS (SELECT 1 FROM jsonb_array_elements(e.places) AS p "
            "WHERE p->>'district' = :district)"
        ),
        {"start": lookback_start, "end": now, "district": district},
    )
    count = int(result.scalar_one())
    hours = max((now - lookback_start).total_seconds() / 3600.0, 1.0)
    return count / hours


async def _upsert_signals(session: AsyncSession, signals: list[Signal]) -> None:
    for signal in signals:
        await session.execute(
            text(
                "INSERT INTO signals "
                "(id, story_id, type, score, window_start, window_end, details) "
                "VALUES (:id, :story_id, :type, :score, :window_start, :window_end, "
                "CAST(:details AS jsonb)) "
                "ON CONFLICT (story_id, type, window_start) DO UPDATE SET "
                "score = EXCLUDED.score, window_end = EXCLUDED.window_end, "
                "details = EXCLUDED.details"
            ),
            {
                "id": signal.id,
                "story_id": signal.story_id,
                "type": signal.type,
                "score": signal.score,
                "window_start": signal.window_start,
                "window_end": signal.window_end,
                "details": _json_dumps(signal.details),
            },
        )


def _json_dumps(value: dict[str, Any]) -> str:
    return json.dumps(value, default=str)


async def _fetch_current_signals(session: AsyncSession, story_id: UUID) -> list[Signal]:
    result = await session.execute(
        text(
            "SELECT id, story_id, type, score, window_start, window_end, details "
            "FROM signals WHERE story_id = :story_id"
        ),
        {"story_id": story_id},
    )
    return [Signal(**dict(row)) for row in result.mappings().all()]


async def _fetch_older_stories(
    session: AsyncSession, before: datetime, lookback_days: float
) -> list[Story]:
    lookback_start = before - timedelta(days=lookback_days)
    result = await session.execute(
        text(
            f"SELECT {_STORY_SELECT_COLUMNS} FROM stories "
            "WHERE first_seen >= :start AND first_seen < :before"
        ),
        {"start": lookback_start, "before": before},
    )
    return [_story_from_row(row) for row in result.mappings().all()]


async def _debounce_allows(story_id: UUID, settings: Settings) -> bool:
    redis = Redis.from_url(settings.redis_url)
    try:
        key = f"tremor:detect-signals-debounce:{story_id}"
        # SET ... NX EX: True only for the first caller within the window.
        return bool(await redis.set(key, "1", nx=True, ex=settings.signal_debounce_seconds))
    finally:
        await redis.aclose()


async def _last_verify_score(redis: Redis, story_id: UUID) -> float | None:
    raw = await redis.get(f"tremor:verify-last-score:{story_id}")
    return float(raw) if raw is not None else None


async def _record_verify_sent(redis: Redis, story_id: UUID, score: float) -> None:
    await redis.set(f"tremor:verify-last-score:{story_id}", repr(score))


# --- assign_story ---


async def _assign_story_async(item_id: str) -> dict[str, Any] | None:
    try:
        parsed_id = UUID(item_id)
    except ValueError:
        logger.warning("assign_story: %r is not a valid UUID, skipping", item_id)
        return None

    settings = get_settings()
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            raw_item = await _load_raw_item(session, parsed_id)
            if raw_item is None:
                logger.info("assign_story: raw_items row %s not found, skipping", item_id)
                return None
            enriched = await _load_enrichment(session, parsed_id)
            if enriched is None:
                logger.info("assign_story: no enrichment yet for %s, skipping", item_id)
                return None

            # Advisory lock first: it begins this session's transaction, and
            # every subsequent query below runs inside it, so the lock is
            # held for the whole read-candidates -> assign -> write cycle.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key)::bigint)"),
                {"key": _ASSIGNMENT_LOCK_KEY},
            )

            candidates = await _fetch_candidate_stories(
                session, enriched.embedding, raw_item.published_at, settings
            )
            # Anti-chaining (docs/DECISIONS.md PE2-003) needs each candidate's
            # existing members; reuses the same query title recomputation
            # already does, just for every candidate instead of one story.
            candidate_members = {
                candidate.id: await _fetch_story_members(session, candidate.id)
                for candidate in candidates
            }
            detector = EmbeddingStoryDetector(settings)
            assigned = await detector.assign(
                enriched,
                candidates,
                raw_item=raw_item,
                now=raw_item.published_at,
                candidate_members=candidate_members,
            )
            is_new = not any(c.id == assigned.id for c in candidates)

            if is_new:
                await _insert_new_story(session, assigned)
            else:
                await _update_joined_story(session, assigned)

            await _link_story_item(session, assigned.id, parsed_id)

            if not is_new and assigned.item_count % settings.story_title_recompute_step == 0:
                members = await _fetch_story_members(session, assigned.id)
                title, summary = recompute_title_summary(assigned.centroid, members, settings)
                await _update_story_title(session, assigned.id, title, summary)

            await session.commit()
        return await _finish_assign(assigned.id, is_new, settings)
    finally:
        await engine.dispose()


async def _finish_assign(story_id: UUID, is_new: bool, settings: Settings) -> dict[str, Any]:
    if settings.story_on_enrich and await _debounce_allows(story_id, settings):
        app.send_task("worker.tasks.detect_signals", args=[str(story_id)])
    return {"story_id": str(story_id), "created_new": is_new}


# --- detect_signals ---


async def _detect_signals_async(story_id: str) -> dict[str, Any] | None:
    try:
        parsed_id = UUID(story_id)
    except ValueError:
        logger.warning("detect_signals: %r is not a valid UUID, skipping", story_id)
        return None

    settings = get_settings()
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            result = await session.execute(
                text(f"SELECT {_STORY_SELECT_COLUMNS} FROM stories WHERE id = :id"),
                {"id": parsed_id},
            )
            row = result.mappings().first()
            if row is None:
                logger.info("detect_signals: story %s not found, skipping", story_id)
                return None
            story = _story_from_row(row)

            items, published_at = await _fetch_story_enriched_items(session, parsed_id)
            if not items:
                return {"story_id": story_id, "signals": []}
            now = max(published_at.values())
            district_baseline_rate = await _fetch_district_baseline_rate(
                session, story.district, now
            )
            older_stories = await _fetch_older_stories(
                session, story.first_seen, settings.new_claim_lookback_days
            )
            author_keys = await _fetch_author_keys(session, parsed_id)

            detector = WindowSignalDetector(settings)
            signals = await detector.detect(
                story,
                items,
                published_at=published_at,
                now=now,
                district_baseline_rate=district_baseline_rate,
                older_stories=older_stories,
                author_keys=author_keys,
            )
            await _upsert_signals(session, signals)
            await session.commit()

            all_current_signals = await _fetch_current_signals(session, parsed_id)

        escalation_score = compute_escalation_score(all_current_signals, settings)
        if settings.verify_on_signal:
            redis = Redis.from_url(settings.redis_url)
            try:
                last_sent = await _last_verify_score(redis, parsed_id)
                if should_send_verify(escalation_score, last_sent, settings):
                    app.send_task("worker.tasks.verify_story", args=[str(parsed_id)])
                    await _record_verify_sent(redis, parsed_id, escalation_score)
            finally:
                await redis.aclose()

        return {
            "story_id": story_id,
            "signals": [s.type for s in signals],
            "escalation_score": escalation_score,
        }
    finally:
        await engine.dispose()


# --- detect_signals_all (beat) ---


async def _detect_signals_all_async() -> dict[str, Any]:
    settings = get_settings()
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            active_since = datetime.now(UTC) - timedelta(hours=settings.story_active_hours)
            result = await session.execute(
                text("SELECT id FROM stories WHERE last_seen >= :active_since"),
                {"active_since": active_since},
            )
            story_ids = [row[0] for row in result.all()]
    finally:
        await engine.dispose()

    for story_id in story_ids:
        app.send_task("worker.tasks.detect_signals", args=[str(story_id)])
    return {"scheduled": len(story_ids)}


# --- stories_backfill ---


async def _stories_backfill_async(limit: int) -> dict[str, Any]:
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            result = await session.execute(
                text(
                    "SELECT r.id FROM raw_items r "
                    "JOIN enrichments e ON e.item_id = r.id "
                    "LEFT JOIN story_items si ON si.item_id = r.id "
                    "WHERE si.item_id IS NULL "
                    "ORDER BY r.published_at ASC LIMIT :limit"
                ),
                {"limit": limit},
            )
            item_ids = [row[0] for row in result.all()]
    finally:
        await engine.dispose()

    processed = 0
    for item_id in item_ids:
        outcome = await _assign_story_async(str(item_id))
        if outcome is not None:
            processed += 1
    return {"processed": processed, "requested_limit": limit}


# --- merge_stories (beat) ---


async def _merge_stories_async() -> dict[str, Any]:
    settings = get_settings()
    engine, sessionmaker = create_scoped_sessionmaker()
    merged_pairs: list[tuple[str, str]] = []
    try:
        async with sessionmaker() as session:
            # Same advisory lock `assign_story` takes, and for the same
            # reason: without it, a story could be deleted out from under
            # an in-flight assign_story that already picked it as the
            # candidate to join, causing a foreign-key violation on
            # story_items (see docs/DECISIONS.md PE-004). Held for this
            # whole merge pass, not just one pair, so no assignment can
            # start mid-merge either.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key)::bigint)"),
                {"key": _ASSIGNMENT_LOCK_KEY},
            )

            active_since = datetime.now(UTC) - timedelta(hours=settings.story_active_hours)
            result = await session.execute(
                text(
                    f"SELECT {_STORY_SELECT_COLUMNS} FROM stories WHERE last_seen >= :active_since"
                ),
                {"active_since": active_since},
            )
            active_stories = [_story_from_row(row) for row in result.mappings().all()]

            merged_ids: set[UUID] = set()
            for i, a in enumerate(active_stories):
                if a.id in merged_ids:
                    continue
                for b in active_stories[i + 1 :]:
                    if b.id in merged_ids:
                        continue
                    if cosine_similarity(a.centroid, b.centroid) >= settings.story_merge_threshold:
                        # Phase E2 (docs/DECISIONS.md PE2-004): centroid
                        # closeness alone isn't enough — don't merge if the
                        # combined members' own mean pairwise similarity
                        # would fall below the cohesion floor. Only fetches
                        # members for pairs that already cleared the
                        # centroid-similarity gate above.
                        a_members = await _fetch_story_members(session, a.id)
                        b_members = await _fetch_story_members(session, b.id)
                        cohesive = merge_keeps_cohesion(
                            [e for _t, e in a_members], [e for _t, e in b_members], settings
                        )
                        if not cohesive:
                            continue
                        older, newer = (a, b) if a.first_seen <= b.first_seen else (b, a)
                        await _merge_one(session, keep=older, drop=newer)
                        merged_ids.add(newer.id)
                        merged_pairs.append((str(older.id), str(newer.id)))
            await session.commit()
    finally:
        await engine.dispose()
    return {"merged_pairs": merged_pairs}


async def _merge_one(session: AsyncSession, *, keep: Story, drop: Story) -> None:
    await session.execute(
        text(
            "UPDATE story_items SET story_id = :keep WHERE story_id = :drop "
            "AND item_id NOT IN (SELECT item_id FROM story_items WHERE story_id = :keep)"
        ),
        {"keep": keep.id, "drop": drop.id},
    )
    await session.execute(text("DELETE FROM story_items WHERE story_id = :drop"), {"drop": drop.id})
    # signals(story_id, type, window_start) is unique: a straight repoint can
    # collide with a signal the surviving story already has for the same
    # (type, window_start). Drop the loser's row in that case; keep.id's own
    # signal already covers that window.
    await session.execute(
        text(
            "DELETE FROM signals s1 WHERE s1.story_id = :drop AND EXISTS ("
            "SELECT 1 FROM signals s2 WHERE s2.story_id = :keep AND s2.type = s1.type "
            "AND s2.window_start = s1.window_start)"
        ),
        {"drop": drop.id, "keep": keep.id},
    )
    await session.execute(
        text("UPDATE signals SET story_id = :keep WHERE story_id = :drop"),
        {"keep": keep.id, "drop": drop.id},
    )
    # Alerts already pointing at the merged-away story must keep working.
    await session.execute(
        text("UPDATE alerts SET story_id = :keep WHERE story_id = :drop"),
        {"keep": keep.id, "drop": drop.id},
    )
    new_item_count_result = await session.execute(
        text("SELECT count(*) FROM story_items WHERE story_id = :keep"), {"keep": keep.id}
    )
    new_item_count = new_item_count_result.scalar_one()
    await session.execute(
        text(
            "UPDATE stories SET item_count = :item_count, "
            "last_seen = GREATEST(last_seen, :drop_last_seen) "
            "WHERE id = :keep"
        ),
        {"keep": keep.id, "item_count": new_item_count, "drop_last_seen": drop.last_seen},
    )
    await session.execute(
        text(
            "INSERT INTO audit_log (id, actor, action, entity_type, entity_id, details) "
            "VALUES (gen_random_uuid(), 'worker.tasks.merge_stories', 'story.merge', 'story', "
            ":keep, CAST(:details AS jsonb))"
        ),
        {"keep": keep.id, "details": _json_dumps({"merged_story_id": str(drop.id)})},
    )
    await session.execute(text("DELETE FROM stories WHERE id = :drop"), {"drop": drop.id})


# --- task registration ---


@app.task(name="worker.tasks.assign_story")
def assign_story(item_id: str) -> dict[str, Any] | None:
    return asyncio.run(_assign_story_async(item_id))


@app.task(name="worker.tasks.detect_signals")
def detect_signals(story_id: str) -> dict[str, Any] | None:
    return asyncio.run(_detect_signals_async(story_id))


@app.task(name="worker.tasks.detect_signals_all")
def detect_signals_all() -> dict[str, Any]:
    return asyncio.run(_detect_signals_all_async())


@app.task(name="worker.tasks.stories_backfill")
def stories_backfill(limit: int = 500) -> dict[str, Any]:
    return asyncio.run(_stories_backfill_async(limit))


@app.task(name="worker.tasks.merge_stories")
def merge_stories() -> dict[str, Any]:
    return asyncio.run(_merge_stories_async())
