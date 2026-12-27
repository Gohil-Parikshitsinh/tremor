from __future__ import annotations

from contracts.models import Language, RawItem, SourceType
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.common import Page
from api.services import items as items_service

router = APIRouter(prefix="/v1/items", tags=["items"])


@router.get("")
async def list_items(
    language: Language | None = None,
    source_type: SourceType | None = None,
    unlabelled_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[RawItem]:
    items, total = await items_service.list_items(
        session,
        language=language,
        source_type=source_type,
        unlabelled_only=unlabelled_only,
        limit=limit,
        offset=offset,
    )
    return Page[RawItem](items=items, total=total, limit=limit, offset=offset)
