from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from contracts.models import Alert, AlertCategory, AlertStatus, Severity
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.alert import Alert as AlertRow
from api.services.converters import alert_to_model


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
    session: AsyncSession, alert_id: UUID, *, action: str, reviewed_by: str
) -> Alert | None:
    row = await session.get(AlertRow, alert_id)
    if row is None:
        return None
    row.status = "approved" if action == "approve" else "dismissed"
    row.reviewed_by = reviewed_by
    row.reviewed_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(row)
    return alert_to_model(row)
