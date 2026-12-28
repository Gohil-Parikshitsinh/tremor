"""Integration tests for worker.tasks.stories against the real Postgres/Redis.

Each test inserts its own `raw_items`/`enrichments` rows directly (controlling
embeddings precisely, rather than depending on a real embedding model), runs
the Celery tasks synchronously via `.run()` (no broker needed — same pattern
`worker/tests/test_enrich_tasks.py` uses), and cleans up afterwards.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from contracts._util import deterministic_embedding
from detection.config import Settings
from enrichment.db import get_sessionmaker
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from worker.app import app as celery_app
from worker.tasks.stories import (
    assign_story,
    detect_signals,
    merge_stories,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def _insert_source(session: AsyncSession) -> UUID:
    source_id = uuid4()
    await session.execute(
        text("INSERT INTO sources (id, type, name, active) VALUES (:id, 'rss', :name, true)"),
        {"id": source_id, "name": f"phase-e-test-source-{source_id}"},
    )
    return source_id


async def _insert_raw_item(
    session: AsyncSession,
    source_id: UUID,
    text_body: str,
    published_at: datetime,
    *,
    author_handle_hash: str | None = "_unset",
) -> UUID:
    item_id = uuid4()
    # Phase E2's distinct-author signal gate (docs/DECISIONS.md PE2-002)
    # needs *some* author identity to count as distinct per item; default to
    # one unique hash per inserted item (a different real poster per test
    # post, the common case these tests simulate) unless a test explicitly
    # passes `author_handle_hash=None` (no hash -> falls back to source_id,
    # i.e. "one distinct source") or a shared value (to simulate one author).
    if author_handle_hash == "_unset":
        author_handle_hash = f"phase-e-test-author-{item_id}"
    await session.execute(
        text(
            "INSERT INTO raw_items "
            "(id, source_id, external_id, author_handle_hash, text, language, "
            "published_at, collected_at, content_hash) "
            "VALUES (:id, :source_id, :external_id, :author_handle_hash, :text, 'en', "
            ":published_at, :collected_at, :content_hash)"
        ),
        {
            "id": item_id,
            "source_id": source_id,
            "external_id": f"phase-e-test-{item_id}",
            "author_handle_hash": author_handle_hash,
            "text": text_body,
            "published_at": published_at,
            "collected_at": published_at,
            "content_hash": f"phase-e-test-hash-{item_id}",
        },
    )
    return item_id


async def _insert_enrichment(
    session: AsyncSession,
    item_id: UUID,
    embedding: list[float],
    *,
    district: str | None = None,
    inflammatory_score: float = 0.0,
) -> None:
    embedding_literal = "[" + ",".join(repr(float(x)) for x in embedding) + "]"
    places = [{"name": district, "kind": "district", "district": district}] if district else []
    await session.execute(
        text(
            "INSERT INTO enrichments "
            "(item_id, embedding, places, entities, inflammatory_score, toxicity_score, "
            "model_versions) "
            "VALUES (:item_id, CAST(:embedding AS vector), CAST(:places AS jsonb), "
            "'[]'::jsonb, :inflammatory_score, 0.0, '{}'::jsonb)"
        ),
        {
            "item_id": item_id,
            "embedding": embedding_literal,
            "places": __import__("json").dumps(places),
            "inflammatory_score": inflammatory_score,
        },
    )


async def _cleanup(session: AsyncSession, source_id: UUID, item_ids: list[UUID]) -> None:
    await session.execute(
        text(
            "DELETE FROM signals WHERE story_id IN ("
            "SELECT story_id FROM story_items WHERE item_id = ANY(:ids))"
        ),
        {"ids": item_ids},
    )
    await session.execute(
        text(
            "DELETE FROM stories WHERE id IN "
            "(SELECT story_id FROM story_items WHERE item_id = ANY(:ids))"
        ),
        {"ids": item_ids},
    )
    await session.execute(
        text("DELETE FROM story_items WHERE item_id = ANY(:ids)"), {"ids": item_ids}
    )
    await session.execute(
        text("DELETE FROM enrichments WHERE item_id = ANY(:ids)"), {"ids": item_ids}
    )
    await session.execute(text("DELETE FROM raw_items WHERE id = ANY(:ids)"), {"ids": item_ids})
    await session.execute(text("DELETE FROM sources WHERE id = :id"), {"id": source_id})
    await session.commit()


async def _clear_debounce_keys(story_ids: list[UUID]) -> None:
    redis = Redis.from_url("redis://localhost:6379/0")
    try:
        for story_id in story_ids:
            await redis.delete(f"tremor:detect-signals-debounce:{story_id}")
            await redis.delete(f"tremor:verify-last-score:{story_id}")
    finally:
        await redis.aclose()


async def test_assign_story_creates_new_story_and_links_item(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)
    item_id = await _insert_raw_item(db_session, source_id, "A brand new topic.", now)
    await _insert_enrichment(db_session, item_id, deterministic_embedding("brand new topic"))
    await db_session.commit()
    try:
        result = await asyncio.to_thread(assign_story.run, str(item_id))
        assert result is not None
        story_id = UUID(result["story_id"])
        assert result["created_new"] is True

        row = (
            await db_session.execute(
                text("SELECT item_count FROM stories WHERE id = :id"), {"id": story_id}
            )
        ).first()
        assert row is not None
        assert row[0] == 1

        link = (
            await db_session.execute(
                text("SELECT 1 FROM story_items WHERE story_id = :sid AND item_id = :iid"),
                {"sid": story_id, "iid": item_id},
            )
        ).first()
        assert link is not None
    finally:
        await _cleanup(db_session, source_id, [item_id])


async def test_assign_story_joins_similar_existing_story(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)
    text_body = "contaminated water rumour spreading across the city"
    embedding = deterministic_embedding(text_body)

    item1 = await _insert_raw_item(db_session, source_id, text_body, now)
    await _insert_enrichment(db_session, item1, embedding)
    await db_session.commit()

    item2 = await _insert_raw_item(db_session, source_id, text_body, now + timedelta(minutes=5))
    await _insert_enrichment(db_session, item2, embedding)
    await db_session.commit()

    try:
        result1 = await asyncio.to_thread(assign_story.run, str(item1))
        assert result1 is not None
        story_id = UUID(result1["story_id"])

        result2 = await asyncio.to_thread(assign_story.run, str(item2))
        assert result2 is not None
        assert UUID(result2["story_id"]) == story_id  # same story, not a second one

        row = (
            await db_session.execute(
                text("SELECT item_count FROM stories WHERE id = :id"), {"id": story_id}
            )
        ).first()
        assert row is not None
        assert row[0] == 2
    finally:
        await _cleanup(db_session, source_id, [item1, item2])


async def test_concurrent_assignment_of_near_duplicate_items_creates_one_story(
    db_session: AsyncSession,
) -> None:
    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)
    text_body = "market vendor dispute escalating quickly in rajkot"
    embedding = deterministic_embedding(text_body)

    item1 = await _insert_raw_item(db_session, source_id, text_body, now)
    item2 = await _insert_raw_item(db_session, source_id, text_body, now + timedelta(seconds=1))
    await _insert_enrichment(db_session, item1, embedding)
    await _insert_enrichment(db_session, item2, embedding)
    await db_session.commit()

    try:
        results = await asyncio.gather(
            asyncio.to_thread(assign_story.run, str(item1)),
            asyncio.to_thread(assign_story.run, str(item2)),
        )
        story_ids = {r["story_id"] for r in results if r is not None}
        # The advisory lock serializes the two assignments: whichever runs
        # second must see the first one's story as a candidate and join it.
        assert len(story_ids) == 1

        count = (
            await db_session.execute(
                text("SELECT count(*) FROM stories WHERE id = ANY(:ids)"),
                {"ids": list(story_ids)},
            )
        ).scalar_one()
        assert count == 1
    finally:
        await _cleanup(db_session, source_id, [item1, item2])


async def test_detect_signals_is_idempotent(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)
    text_body = "a rapidly spreading claim"
    embedding = deterministic_embedding(text_body)
    item_ids = []
    for i in range(4):
        item_id = await _insert_raw_item(
            db_session, source_id, f"{text_body} {i}", now - timedelta(minutes=i * 5)
        )
        await _insert_enrichment(db_session, item_id, embedding, inflammatory_score=0.9)
        item_ids.append(item_id)
    await db_session.commit()

    try:
        story_id: UUID | None = None
        for item_id in item_ids:
            result = await asyncio.to_thread(assign_story.run, str(item_id))
            assert result is not None
            story_id = UUID(result["story_id"])
        assert story_id is not None
        await _clear_debounce_keys([story_id])

        await asyncio.to_thread(detect_signals.run, str(story_id))
        count1 = (
            await db_session.execute(
                text("SELECT count(*) FROM signals WHERE story_id = :id"), {"id": story_id}
            )
        ).scalar_one()
        assert count1 > 0

        # Re-running detection for the same story/window must update, not
        # duplicate, each (story_id, type, window_start) row.
        await asyncio.to_thread(detect_signals.run, str(story_id))
        count2 = (
            await db_session.execute(
                text("SELECT count(*) FROM signals WHERE story_id = :id"), {"id": story_id}
            )
        ).scalar_one()
        assert count2 == count1
    finally:
        await _cleanup(db_session, source_id, item_ids)


async def test_verify_story_not_sent_when_disabled(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from worker.tasks import stories as stories_tasks

    monkeypatch.setattr(
        stories_tasks, "get_settings", lambda: Settings(verify_on_signal=False)
    )
    sent: list[tuple[str, tuple[object, ...]]] = []
    monkeypatch.setattr(
        celery_app, "send_task", lambda name, args=(), **kw: sent.append((name, tuple(args)))
    )

    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)
    text_body = "an extremely provocative viral claim"
    embedding = deterministic_embedding(text_body)
    item_ids = []
    for i in range(6):
        item_id = await _insert_raw_item(
            db_session, source_id, f"{text_body} {i}", now - timedelta(minutes=i * 2)
        )
        await _insert_enrichment(db_session, item_id, embedding, inflammatory_score=0.95)
        item_ids.append(item_id)
    await db_session.commit()

    try:
        story_id: UUID | None = None
        for item_id in item_ids:
            result = await asyncio.to_thread(assign_story.run, str(item_id))
            assert result is not None
            story_id = UUID(result["story_id"])
        assert story_id is not None

        await asyncio.to_thread(detect_signals.run, str(story_id))
        assert not any(name == "worker.tasks.verify_story" for name, _args in sent)
    finally:
        await _cleanup(db_session, source_id, item_ids)


async def test_merge_stories_repoints_alerts(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)
    text_body = "the exact same emerging event described twice"
    embedding = deterministic_embedding(text_body)

    older_item = await _insert_raw_item(db_session, source_id, text_body, now)
    await _insert_enrichment(db_session, older_item, embedding)
    await db_session.commit()
    older_result = await asyncio.to_thread(assign_story.run, str(older_item))
    assert older_result is not None
    older_story_id = UUID(older_result["story_id"])

    # Force a second, separate story with (numerically) the identical
    # centroid, simulating two concurrent-but-not-locked assignments that
    # produced duplicate stories for the same event (what merge_stories is
    # for) — insert it directly rather than relying on assign_story's own
    # join logic (which would correctly just join the one above).
    newer_story_id = uuid4()
    newer_item = await _insert_raw_item(
        db_session, source_id, text_body, now + timedelta(minutes=1)
    )
    await _insert_enrichment(db_session, newer_item, embedding)
    embedding_literal = "[" + ",".join(repr(float(x)) for x in embedding) + "]"
    await db_session.execute(
        text(
            "INSERT INTO stories (id, title, summary, centroid, first_seen, last_seen, "
            "item_count) VALUES (:id, 'dup', 'dup', CAST(:centroid AS vector), :t, :t, 1)"
        ),
        {"id": newer_story_id, "centroid": embedding_literal, "t": now + timedelta(minutes=1)},
    )
    await db_session.execute(
        text("INSERT INTO story_items (story_id, item_id) VALUES (:sid, :iid)"),
        {"sid": newer_story_id, "iid": newer_item},
    )
    alert_id = uuid4()
    await db_session.execute(
        text(
            "INSERT INTO alerts (id, story_id, risk_score, severity, category, status, "
            "reasoning, evidence) VALUES (:id, :sid, 0.5, 'medium', 'tension', 'pending', "
            "'[]'::jsonb, '[]'::jsonb)"
        ),
        {"id": alert_id, "sid": newer_story_id},
    )
    await db_session.commit()

    try:
        await asyncio.to_thread(merge_stories.run)

        alert_row = (
            await db_session.execute(
                text("SELECT story_id FROM alerts WHERE id = :id"), {"id": alert_id}
            )
        ).first()
        assert alert_row is not None
        assert alert_row[0] == older_story_id  # repointed to the surviving (older) story

        gone = (
            await db_session.execute(
                text("SELECT 1 FROM stories WHERE id = :id"), {"id": newer_story_id}
            )
        ).first()
        assert gone is None  # the duplicate story itself was removed
    finally:
        await db_session.execute(text("DELETE FROM alerts WHERE id = :id"), {"id": alert_id})
        await _cleanup(db_session, source_id, [older_item, newer_item])


async def test_merge_stories_skips_a_pair_whose_members_are_not_cohesive(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Phase E2 (docs/DECISIONS.md PE2-004): two stories' *centroids* can
    coincidentally land close together (forced here, as if two unrelated
    stories happened to drift to near-identical centroids) without their
    actual members agreeing with each other at all — merging them anyway
    would silently combine two different real events. `merge_keeps_cohesion`
    must refuse that merge even though the centroid-similarity gate alone
    would have allowed it."""
    from worker.tasks import stories as stories_tasks

    monkeypatch.setattr(
        stories_tasks,
        "get_settings",
        lambda: Settings(story_merge_threshold=0.5, story_merge_min_cohesion=0.9),
    )

    source_id = await _insert_source(db_session)
    now = datetime.now(UTC)

    # Two members per story, deliberately about unrelated topics so their
    # embeddings don't agree with each other (mean pairwise similarity well
    # under the 0.9 cohesion floor configured above).
    a_text1, a_text2 = "completely unrelated civic topic one", "a second unrelated angle on it"
    b_text1, b_text2 = "an entirely different sports topic", "yet another unrelated weather note"

    a_item1 = await _insert_raw_item(db_session, source_id, a_text1, now)
    a_item2 = await _insert_raw_item(db_session, source_id, a_text2, now)
    await _insert_enrichment(db_session, a_item1, deterministic_embedding(a_text1))
    await _insert_enrichment(db_session, a_item2, deterministic_embedding(a_text2))

    b_item1 = await _insert_raw_item(db_session, source_id, b_text1, now + timedelta(minutes=1))
    b_item2 = await _insert_raw_item(db_session, source_id, b_text2, now + timedelta(minutes=1))
    await _insert_enrichment(db_session, b_item1, deterministic_embedding(b_text1))
    await _insert_enrichment(db_session, b_item2, deterministic_embedding(b_text2))

    # Force both stories' *stored* centroids to be identical (as if they'd
    # coincidentally drifted together), well above story_merge_threshold=0.5,
    # independent of what their actual members' embeddings say.
    shared_centroid = deterministic_embedding("a shared, forced centroid value")
    shared_centroid_literal = "[" + ",".join(repr(float(x)) for x in shared_centroid) + "]"

    story_a_id, story_b_id = uuid4(), uuid4()
    for story_id, t, items in (
        (story_a_id, now, [a_item1, a_item2]),
        (story_b_id, now + timedelta(minutes=1), [b_item1, b_item2]),
    ):
        await db_session.execute(
            text(
                "INSERT INTO stories (id, title, summary, centroid, first_seen, last_seen, "
                "item_count) VALUES (:id, 'x', 'x', CAST(:centroid AS vector), :t, :t, 2)"
            ),
            {"id": story_id, "centroid": shared_centroid_literal, "t": t},
        )
        for item_id in items:
            await db_session.execute(
                text("INSERT INTO story_items (story_id, item_id) VALUES (:sid, :iid)"),
                {"sid": story_id, "iid": item_id},
            )
    await db_session.commit()

    try:
        await asyncio.to_thread(merge_stories.run)

        for story_id in (story_a_id, story_b_id):
            row = (
                await db_session.execute(
                    text("SELECT item_count FROM stories WHERE id = :id"), {"id": story_id}
                )
            ).first()
            assert row is not None  # neither story was merged away
            assert row[0] == 2  # item_count unchanged, nothing repointed
    finally:
        await db_session.execute(
            text("DELETE FROM stories WHERE id IN (:a, :b)"), {"a": story_a_id, "b": story_b_id}
        )
        await _cleanup(db_session, source_id, [a_item1, a_item2, b_item1, b_item2])
