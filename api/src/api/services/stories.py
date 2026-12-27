from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa
from contracts.models import Story
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.story import Story as StoryRow
from api.services.converters import story_to_model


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
