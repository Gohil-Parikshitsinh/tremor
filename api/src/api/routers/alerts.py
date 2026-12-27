from __future__ import annotations

from uuid import UUID

from contracts.models import Alert, AlertCategory, AlertStatus, Severity
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.common import Page
from api.schemas.requests import AlertReviewRequest
from api.services import alerts as alerts_service

router = APIRouter(prefix="/v1/alerts", tags=["alerts"])


@router.get("")
async def list_alerts(
    status: AlertStatus | None = None,
    severity: Severity | None = None,
    category: AlertCategory | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[Alert]:
    items, total = await alerts_service.list_alerts(
        session, status=status, severity=severity, category=category, limit=limit, offset=offset
    )
    return Page[Alert](items=items, total=total, limit=limit, offset=offset)


@router.get("/{alert_id}")
async def get_alert(alert_id: UUID, session: AsyncSession = Depends(get_session)) -> Alert:
    alert = await alerts_service.get_alert(session, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return alert


@router.post("/{alert_id}/review")
async def review_alert(
    alert_id: UUID,
    payload: AlertReviewRequest,
    session: AsyncSession = Depends(get_session),
) -> Alert:
    alert = await alerts_service.review_alert(
        session, alert_id, action=payload.action, reviewed_by=payload.reviewed_by
    )
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return alert
