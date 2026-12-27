from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa
from geoalchemy2.shape import to_shape
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.alert import Alert as AlertRow
from api.models.story import Story as StoryRow
from api.schemas.map import Hotspot


async def list_hotspots(session: AsyncSession) -> list[Hotspot]:
    """One point per story with a known location, carrying its highest-risk alert."""
    stmt = (
        sa.select(StoryRow, AlertRow)
        .outerjoin(AlertRow, AlertRow.story_id == StoryRow.id)
        .where(StoryRow.area.is_not(None))
    )
    rows = (await session.execute(stmt)).all()

    best: dict[UUID, Hotspot] = {}
    for story, alert in rows:
        current = best.get(story.id)
        if current is not None and (current.risk_score or 0.0) >= (
            alert.risk_score if alert is not None else 0.0
        ):
            continue
        assert story.area is not None  # filtered by the query's WHERE clause
        point = to_shape(story.area)
        best[story.id] = Hotspot(
            story_id=story.id,
            title=story.title,
            lon=point.x,
            lat=point.y,
            district=story.district,
            item_count=story.item_count,
            risk_score=alert.risk_score if alert is not None else None,
            severity=alert.severity if alert is not None else None,  # type: ignore[arg-type]
            category=alert.category if alert is not None else None,  # type: ignore[arg-type]
        )
    return list(best.values())
