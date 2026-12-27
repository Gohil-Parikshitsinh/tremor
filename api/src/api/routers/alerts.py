from __future__ import annotations

from uuid import UUID

from contracts.models import Alert, AlertCategory, AlertStatus, Severity
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.alerts import AlertListItem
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


# Phase C addition. Registered before `/{alert_id}` so the literal path
# segment "queue" is matched first (a UUID-typed path param would otherwise
# reject it with a validation error rather than falling through).
@router.get("/queue")
async def alert_queue(
    status: AlertStatus | None = None,
    severity: Severity | None = None,
    category: AlertCategory | None = None,
    district: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[AlertListItem]:
    items, total = await alerts_service.list_alert_queue(
        session,
        status=status,
        severity=severity,
        category=category,
        district=district,
        limit=limit,
        offset=offset,
    )
    return Page[AlertListItem](items=items, total=total, limit=limit, offset=offset)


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
    try:
        alert = await alerts_service.review_alert(
            session,
            alert_id,
            action=payload.action,
            reviewed_by=payload.reviewed_by,
            note=payload.note,
        )
    except alerts_service.AlertAlreadyReviewedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return alert
