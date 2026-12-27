from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from api.models.raw_item import RawItem as RawItemRow
from api.models.signal import Signal as SignalRow
from api.models.source import Source as SourceRow
from api.models.story import Story as StoryRow
from api.models.story import StoryItem as StoryItemRow
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def story_with_items_and_signals(
    db_session: AsyncSession,
) -> AsyncGenerator[tuple[StoryRow, list[RawItemRow], SignalRow]]:
    now = datetime.now(UTC)
    story = StoryRow(
        id=uuid4(),
        title="Story detail test story",
        summary="summary",
        centroid=[0.0] * 1024,
        district="StoryDetailTestDistrict",
        first_seen=now - timedelta(hours=2),
        last_seen=now,
        item_count=2,
    )
    db_session.add(story)
    source = SourceRow(id=uuid4(), type="reddit", name="Test source", active=True)
    db_session.add(source)
    await db_session.commit()

    older = RawItemRow(
        id=uuid4(),
        source_id=source.id,
        external_id=f"story-detail-older-{uuid4()}",
        text="Older item in the story.",
        language="en",
        published_at=now - timedelta(hours=1),
        content_hash=f"story-detail-older-{uuid4()}",
    )
    newer = RawItemRow(
        id=uuid4(),
        source_id=source.id,
        external_id=f"story-detail-newer-{uuid4()}",
        text="Newer item in the story.",
        language="en",
        published_at=now,
        content_hash=f"story-detail-newer-{uuid4()}",
    )
    db_session.add_all([older, newer])
    await db_session.commit()

    db_session.add_all(
        [
            StoryItemRow(story_id=story.id, item_id=older.id),
            StoryItemRow(story_id=story.id, item_id=newer.id),
        ]
    )

    signal = SignalRow(
        id=uuid4(),
        story_id=story.id,
        type="spike",
        score=0.5,
        window_start=now - timedelta(hours=1),
        window_end=now,
        details={},
    )
    db_session.add(signal)
    await db_session.commit()

    try:
        yield story, [older, newer], signal
    finally:
        await db_session.delete(signal)
        await db_session.execute(
            sa.delete(StoryItemRow).where(StoryItemRow.story_id == story.id)
        )
        await db_session.delete(older)
        await db_session.delete(newer)
        await db_session.delete(source)
        await db_session.delete(await db_session.get(StoryRow, story.id))
        await db_session.commit()


async def test_story_items_newest_first_with_source_type(
    client: AsyncClient,
    story_with_items_and_signals: tuple[StoryRow, list[RawItemRow], SignalRow],
) -> None:
    story, (older, newer), _signal = story_with_items_and_signals
    response = await client.get(f"/v1/stories/{story.id}/items")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    ids = [item["id"] for item in body["items"]]
    assert ids == [str(newer.id), str(older.id)]
    assert body["items"][0]["source_type"] == "reddit"
    assert "author_handle_hash" not in body["items"][0]


async def test_story_signals_returns_signal(
    client: AsyncClient,
    story_with_items_and_signals: tuple[StoryRow, list[RawItemRow], SignalRow],
) -> None:
    story, _items, signal = story_with_items_and_signals
    response = await client.get(f"/v1/stories/{story.id}/signals")
    assert response.status_code == 200
    body = response.json()
    assert any(item["id"] == str(signal.id) for item in body)


async def test_story_items_404_for_unknown_story(client: AsyncClient) -> None:
    response = await client.get(f"/v1/stories/{uuid4()}/items")
    assert response.status_code == 404


async def test_story_signals_404_for_unknown_story(client: AsyncClient) -> None:
    response = await client.get(f"/v1/stories/{uuid4()}/signals")
    assert response.status_code == 404
