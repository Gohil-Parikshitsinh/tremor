from __future__ import annotations

import sqlalchemy as sa
from contracts.models import Label, RawItem
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.label import Label as LabelRow
from api.models.raw_item import RawItem as RawItemRow
from api.schemas.requests import LabelCreateRequest
from api.services.converters import label_to_model, raw_item_to_model


async def create_label(session: AsyncSession, payload: LabelCreateRequest) -> Label:
    row = LabelRow(
        item_id=payload.item_id,
        label=payload.label,
        severity=payload.severity,
        labeller=payload.labeller,
        notes=payload.notes,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return label_to_model(row)


async def next_unlabelled_item(session: AsyncSession) -> RawItem | None:
    stmt = (
        sa.select(RawItemRow)
        .outerjoin(LabelRow, LabelRow.item_id == RawItemRow.id)
        .where(LabelRow.id.is_(None))
        .order_by(RawItemRow.published_at.asc())
        .limit(1)
    )
    row = (await session.execute(stmt)).scalars().first()
    return raw_item_to_model(row) if row is not None else None
