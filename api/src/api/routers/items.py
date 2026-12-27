from __future__ import annotations

from contracts.models import RawItem
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.common import Page
from api.services import items as items_service

router = APIRouter(prefix="/v1/items", tags=["items"])


@router.get("")
async def list_items(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[RawItem]:
    items, total = await items_service.list_items(session, limit=limit, offset=offset)
    return Page[RawItem](items=items, total=total, limit=limit, offset=offset)
