from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa
from contracts.models import Signal as SignalModel
from contracts.models import Story
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.raw_item import RawItem as RawItemRow
from api.models.signal import Signal as SignalRow
from api.models.source import Source as SourceRow
from api.models.story import Story as StoryRow
from api.models.story import StoryItem as StoryItemRow
from api.schemas.stories import StoryItemOut
from api.services.converters import story_item_to_model, story_to_model


async def list_stories(
    session: AsyncSession, *, limit: int = 50, offset: int = 0
) -> tuple[list[Story], int]:
    total = (await session.execute(sa.select(sa.func.count()).select_from(StoryRow))).scalar_one()
    stmt = sa.select(StoryRow).order_by(StoryRow.last_seen.desc()).limit(limit).offset(offset)
    rows = (await session.execute(stmt)).scalars().all()
    return [story_to_model(row) for row in rows], total


async def get_story(session: AsyncSession, story_id: UUID) -> Story | None:
    row = await session.get(StoryRow, story_id)
    return story_to_model(row) if row is not None else None


async def list_story_items(
    session: AsyncSession, story_id: UUID, *, limit: int = 50, offset: int = 0
) -> tuple[list[StoryItemOut], int]:
    """Phase C: `GET /v1/stories/{id}/items` — the story's member items, newest
    first, each with its source's type/name attached (one joined query)."""
    base_join = sa.join(
        StoryItemRow,
        RawItemRow,
        StoryItemRow.item_id == RawItemRow.id,
    ).join(SourceRow, RawItemRow.source_id == SourceRow.id)

    total = (
        await session.execute(
            sa.select(sa.func.count())
            .select_from(base_join)
            .where(StoryItemRow.story_id == story_id)
        )
    ).scalar_one()

    stmt = (
        sa.select(RawItemRow, SourceRow)
        .select_from(base_join)
        .where(StoryItemRow.story_id == story_id)
        .order_by(RawItemRow.published_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).all()
    return [story_item_to_model(item_row, source_row) for item_row, source_row in rows], total


async def list_story_signals(session: AsyncSession, story_id: UUID) -> list[SignalModel]:
    """Phase C: `GET /v1/stories/{id}/signals` — newest window first."""
    stmt = (
        sa.select(SignalRow)
        .where(SignalRow.story_id == story_id)
        .order_by(SignalRow.window_end.desc(), SignalRow.window_start.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        SignalModel(
            id=row.id,
            story_id=row.story_id,
            type=row.type,  # type: ignore[arg-type]
            score=row.score,
            window_start=row.window_start,
            window_end=row.window_end,
            details=row.details,
        )
        for row in rows
    ]
