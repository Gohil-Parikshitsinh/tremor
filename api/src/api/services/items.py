from __future__ import annotations

import sqlalchemy as sa
from contracts.models import Language, RawItem, SourceType
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.label import Label as LabelRow
from api.models.raw_item import RawItem as RawItemRow
from api.models.source import Source as SourceRow
from api.services.converters import raw_item_to_model


async def list_items(
    session: AsyncSession,
    *,
    language: Language | None = None,
    source_type: SourceType | None = None,
    unlabelled_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[RawItem], int]:
    filters: list[sa.ColumnElement[bool]] = []
    needs_source_join = source_type is not None
    if language is not None:
        filters.append(RawItemRow.language == language)
    if source_type is not None:
        filters.append(SourceRow.type == source_type)
    if unlabelled_only:
        filters.append(LabelRow.id.is_(None))

    count_stmt = sa.select(sa.func.count(sa.distinct(RawItemRow.id))).select_from(RawItemRow)
    stmt = sa.select(RawItemRow).order_by(RawItemRow.published_at.desc())
    if needs_source_join:
        count_stmt = count_stmt.join(SourceRow, SourceRow.id == RawItemRow.source_id)
        stmt = stmt.join(SourceRow, SourceRow.id == RawItemRow.source_id)
    if unlabelled_only:
        count_stmt = count_stmt.outerjoin(LabelRow, LabelRow.item_id == RawItemRow.id)
        stmt = stmt.outerjoin(LabelRow, LabelRow.item_id == RawItemRow.id).distinct()
    count_stmt = count_stmt.where(*filters)
    stmt = stmt.where(*filters).limit(limit).offset(offset)

    total = (await session.execute(count_stmt)).scalar_one()
    rows = (await session.execute(stmt)).scalars().all()
    return [raw_item_to_model(row) for row in rows], total
