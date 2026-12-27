from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from worker.ingestion import store
from worker.ingestion.build import build_raw_item


async def test_upsert_source_is_idempotent_by_type_and_name(db_session: AsyncSession) -> None:
    id1 = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: idempotent feed", url="https://a.test"
    )
    id2 = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: idempotent feed", url="https://b.test"
    )
    await db_session.commit()
    assert id1 == id2

    row = await store.get_source(db_session, id1)
    assert row is not None
    assert row.url == "https://b.test"


async def test_upsert_source_merges_config_without_clobbering_mutable_state(
    db_session: AsyncSession,
) -> None:
    source_id = await store.upsert_source(
        db_session,
        source_type="rss",
        name="Phase A test: config merge feed",
        config={"etag": "abc123"},
    )
    await db_session.commit()

    # Re-sync from config/sources.yaml-shaped static config: must not erase the
    # ETag a connector previously wrote into this source's config.
    await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: config merge feed", config={}
    )
    await db_session.commit()

    row = await store.get_source(db_session, source_id)
    assert row is not None
    assert row.config.get("etag") == "abc123"


async def test_insert_raw_items_is_empty_safe(db_session: AsyncSession) -> None:
    assert await store.insert_raw_items(db_session, []) == []


async def test_insert_raw_items_deduplicates_by_content_hash(db_session: AsyncSession) -> None:
    source_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: dedup feed"
    )
    await db_session.commit()

    now = datetime.now(UTC)
    item_a = build_raw_item(
        source_id=source_id,
        external_id="ext-a",
        url=None,
        author_handle=None,
        raw_text="Exact same viral post text",
        published_at=now,
        collected_at=now,
        salt="s",
    )
    item_b = build_raw_item(
        source_id=source_id,
        external_id="ext-b",
        url=None,
        author_handle=None,
        raw_text="Exact same viral post text",
        published_at=now,
        collected_at=now,
        salt="s",
    )
    assert item_a is not None and item_b is not None

    new_ids = await store.insert_raw_items(db_session, [item_a, item_b])
    await db_session.commit()
    assert len(new_ids) == 1

    # Re-inserting both (as a re-fetch of the same cycle would) adds nothing.
    new_ids_again = await store.insert_raw_items(db_session, [item_a, item_b])
    await db_session.commit()
    assert new_ids_again == []

    count = (
        await db_session.execute(
            sa.select(sa.func.count())
            .select_from(store.raw_items_table)
            .where(store.raw_items_table.c.source_id == source_id)
        )
    ).scalar_one()
    assert count == 1


async def test_insert_raw_items_deduplicates_within_one_batch(db_session: AsyncSession) -> None:
    source_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: batch dedup feed"
    )
    await db_session.commit()

    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=source_id,
        external_id="ext-same",
        url=None,
        author_handle=None,
        raw_text="Batch-duplicated text",
        published_at=now,
        collected_at=now,
        salt="s",
    )
    assert item is not None
    new_ids = await store.insert_raw_items(db_session, [item, item])
    await db_session.commit()
    assert len(new_ids) == 1


async def test_update_source_fetch_state_increments_and_records_error(
    db_session: AsyncSession,
) -> None:
    source_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: fetch state feed"
    )
    await db_session.commit()

    await store.update_source_fetch_state(
        db_session, source_id, last_error="boom: timed out"
    )
    await db_session.commit()
    row = await store.get_source(db_session, source_id)
    assert row is not None
    assert row.last_error == "boom: timed out"
    assert row.fetch_count == 1

    now = datetime.now(UTC)
    await store.update_source_fetch_state(
        db_session, source_id, last_fetched_at=now, last_error=None
    )
    await db_session.commit()
    row = await store.get_source(db_session, source_id)
    assert row is not None
    assert row.last_error is None
    assert row.fetch_count == 2
    assert row.last_fetched_at is not None


async def test_get_source_returns_none_for_unknown_id(db_session: AsyncSession) -> None:
    assert await store.get_source(db_session, uuid4()) is None


async def test_list_active_sources_excludes_inactive(db_session: AsyncSession) -> None:
    active_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: active feed"
    )
    inactive_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: inactive feed", active=False
    )
    await db_session.commit()

    rows = await store.list_active_sources(db_session)
    ids = {row.id for row in rows}
    assert active_id in ids
    assert inactive_id not in ids
