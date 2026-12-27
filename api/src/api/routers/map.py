from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.map import Hotspot
from api.services import map as map_service

router = APIRouter(prefix="/v1/map", tags=["map"])


@router.get("/hotspots")
async def list_hotspots(session: AsyncSession = Depends(get_session)) -> list[Hotspot]:
    return await map_service.list_hotspots(session)
