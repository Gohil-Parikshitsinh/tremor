from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from enrichment.db import get_sessionmaker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from worker.tasks.enrich import enrich_backfill, enrich_item


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def _insert_source(session: AsyncSession) -> UUID:
    source_id = uuid4()
    await session.execute(
        text("INSERT INTO sources (id, type, name, active) VALUES (:id, 'rss', :name, true)"),
        {"id": source_id, "name": f"phase-b-test-source-{source_id}"},
    )
    return source_id


async def _insert_raw_item(session: AsyncSession, source_id: UUID, text_body: str) -> UUID:
    item_id = uuid4()
    now = datetime.now(UTC)
    await session.execute(
        text(
            "INSERT INTO raw_items "
            "(id, source_id, external_id, text, language, published_at, collected_at, "
            "content_hash) "
            "VALUES (:id, :source_id, :external_id, :text, 'en', :published_at, "
            ":collected_at, :content_hash)"
        ),
        {
            "id": item_id,
            "source_id": source_id,
            "external_id": f"phase-b-test-{item_id}",
            "text": text_body,
            "published_at": now,
            "collected_at": now,
            "content_hash": f"phase-b-test-hash-{item_id}",
        },
    )
    return item_id


async def _cleanup(session: AsyncSession, source_id: UUID, item_ids: list[UUID]) -> None:
    await session.execute(
        text("DELETE FROM enrichments WHERE item_id = ANY(:ids)"), {"ids": item_ids}
    )
    await session.execute(text("DELETE FROM raw_items WHERE id = ANY(:ids)"), {"ids": item_ids})
    await session.execute(text("DELETE FROM sources WHERE id = :id"), {"id": source_id})
    await session.commit()


async def test_enrich_item_missing_item_returns_none_without_raising() -> None:
    result = await asyncio.to_thread(enrich_item.run, str(uuid4()))
    assert result is None


async def test_enrich_item_invalid_uuid_returns_none_without_raising() -> None:
    result = await asyncio.to_thread(enrich_item.run, "not-a-uuid")
    assert result is None


async def test_enrich_item_upserts_and_is_idempotent(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session)
    item_id = await _insert_raw_item(
        db_session, source_id, "URGENT: water supply in Anand got contaminated, share now!!"
    )
    await db_session.commit()
    try:
        result1 = await asyncio.to_thread(enrich_item.run, str(item_id))
        assert result1 == {"item_id": str(item_id)}

        count1 = (
            await db_session.execute(
                text("SELECT count(*) FROM enrichments WHERE item_id = :id"), {"id": item_id}
            )
        ).scalar()
        assert count1 == 1

        row1 = (
            await db_session.execute(
                text("SELECT inflammatory_score FROM enrichments WHERE item_id = :id"),
                {"id": item_id},
            )
        ).first()
        assert row1 is not None

        # Running it again must leave exactly one row (upsert, not insert).
        result2 = await asyncio.to_thread(enrich_item.run, str(item_id))
        assert result2 == {"item_id": str(item_id)}

        count2 = (
            await db_session.execute(
                text("SELECT count(*) FROM enrichments WHERE item_id = :id"), {"id": item_id}
            )
        ).scalar()
        assert count2 == 1
    finally:
        await _cleanup(db_session, source_id, [item_id])


async def test_enrich_backfill_processes_items_with_no_enrichment(
    db_session: AsyncSession,
) -> None:
    source_id = await _insert_source(db_session)
    item_ids = [
        await _insert_raw_item(db_session, source_id, f"Routine civic update number {i}")
        for i in range(3)
    ]
    await db_session.commit()
    try:
        result = await asyncio.to_thread(enrich_backfill.run, 5000)
        assert result["processed"] >= 3

        count = (
            await db_session.execute(
                text("SELECT count(*) FROM enrichments WHERE item_id = ANY(:ids)"),
                {"ids": item_ids},
            )
        ).scalar()
        assert count == 3
    finally:
        await _cleanup(db_session, source_id, item_ids)
