"""Phase C: `GET /v1/overview` router."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.overview import OverviewResponse
from api.services import overview as overview_service

router = APIRouter(prefix="/v1/overview", tags=["overview"])


@router.get("")
async def get_overview(session: AsyncSession = Depends(get_session)) -> OverviewResponse:
    return await overview_service.get_overview(session)
