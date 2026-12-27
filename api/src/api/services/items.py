from __future__ import annotations

import sqlalchemy as sa
from contracts.models import RawItem
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.raw_item import RawItem as RawItemRow
from api.services.converters import raw_item_to_model


async def list_items(
    session: AsyncSession, *, limit: int = 50, offset: int = 0
) -> tuple[list[RawItem], int]:
    total = (await session.execute(sa.select(sa.func.count()).select_from(RawItemRow))).scalar_one()
    stmt = (
        sa.select(RawItemRow).order_by(RawItemRow.published_at.desc()).limit(limit).offset(offset)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [raw_item_to_model(row) for row in rows], total
