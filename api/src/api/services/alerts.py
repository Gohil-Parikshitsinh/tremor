from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from contracts.models import Alert, AlertCategory, AlertStatus, Severity
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.alert import Alert as AlertRow
from api.models.audit_log import AuditLog as AuditLogRow
from api.models.story import Story as StoryRow
from api.schemas.alerts import AlertListItem
from api.services.converters import alert_to_list_item, alert_to_model


class AlertAlreadyReviewedError(Exception):
    """Raised when `/review` is called on an alert that isn't `pending`."""


async def list_alerts(
    session: AsyncSession,
    *,
    status: AlertStatus | None = None,
    severity: Severity | None = None,
    category: AlertCategory | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Alert], int]:
    filters = []
    if status is not None:
        filters.append(AlertRow.status == status)
    if severity is not None:
        filters.append(AlertRow.severity == severity)
    if category is not None:
        filters.append(AlertRow.category == category)

    count_stmt = sa.select(sa.func.count()).select_from(AlertRow).where(*filters)
    total = (await session.execute(count_stmt)).scalar_one()

    stmt = (
        sa.select(AlertRow)
        .where(*filters)
        .order_by(AlertRow.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [alert_to_model(row) for row in rows], total


async def get_alert(session: AsyncSession, alert_id: UUID) -> Alert | None:
    row = await session.get(AlertRow, alert_id)
    return alert_to_model(row) if row is not None else None


async def review_alert(
    session: AsyncSession,
    alert_id: UUID,
    *,
    action: str,
    reviewed_by: str,
    note: str | None = None,
) -> Alert | None:
    row = await session.get(AlertRow, alert_id)
    if row is None:
        return None
    if row.status != "pending":
        raise AlertAlreadyReviewedError(f"alert {alert_id} already reviewed")
    row.status = "approved" if action == "approve" else "dismissed"
    row.reviewed_by = reviewed_by
    row.reviewed_at = datetime.now(UTC)
    session.add(
        AuditLogRow(
            actor=reviewed_by,
            action=f"alert.{action}",
            entity_type="alert",
            entity_id=alert_id,
            details={"note": note} if note else {},
        )
    )
    await session.commit()
    await session.refresh(row)
    return alert_to_model(row)


async def list_alert_queue(
    session: AsyncSession,
    *,
    status: AlertStatus | None = None,
    severity: Severity | None = None,
    category: AlertCategory | None = None,
    district: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AlertListItem], int]:
    """`GET /v1/alerts/queue`: one joined query, no N+1 per row.

    Default sort: pending first, then risk_score desc, then newest.
    """
    filters = []
    if status is not None:
        filters.append(AlertRow.status == status)
    if severity is not None:
        filters.append(AlertRow.severity == severity)
    if category is not None:
        filters.append(AlertRow.category == category)
    if district is not None:
        filters.append(StoryRow.district == district)

    base_join = sa.join(AlertRow, StoryRow, AlertRow.story_id == StoryRow.id)

    count_stmt = (
        sa.select(sa.func.count()).select_from(base_join).where(*filters)
    )
    total = (await session.execute(count_stmt)).scalar_one()

    stmt = (
        sa.select(AlertRow, StoryRow)
        .select_from(base_join)
        .where(*filters)
        .order_by(
            sa.case((AlertRow.status == "pending", 0), else_=1),
            AlertRow.risk_score.desc(),
            AlertRow.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).all()
    return [alert_to_list_item(alert_row, story_row) for alert_row, story_row in rows], total
