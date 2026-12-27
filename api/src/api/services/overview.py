"""Phase C: `GET /v1/overview` — counts for the dashboard's Overview screen."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.alert import Alert as AlertRow
from api.models.raw_item import RawItem as RawItemRow
from api.models.story import Story as StoryRow
from api.schemas.overview import DistrictPendingCount, OverviewResponse


async def get_overview(session: AsyncSession) -> OverviewResponse:
    now = datetime.now(UTC)
    last_24h = now - timedelta(hours=24)

    status_rows = (
        await session.execute(
            sa.select(AlertRow.status, sa.func.count()).group_by(AlertRow.status)
        )
    ).all()
    alerts_by_status = {status: count for status, count in status_rows}

    severity_rows = (
        await session.execute(
            sa.select(AlertRow.severity, sa.func.count()).group_by(AlertRow.severity)
        )
    ).all()
    alerts_by_severity = {severity: count for severity, count in severity_rows}

    stories_active_24h = (
        await session.execute(
            sa.select(sa.func.count())
            .select_from(StoryRow)
            .where(StoryRow.last_seen >= last_24h)
        )
    ).scalar_one()

    items_collected_24h = (
        await session.execute(
            sa.select(sa.func.count())
            .select_from(RawItemRow)
            .where(RawItemRow.collected_at >= last_24h)
        )
    ).scalar_one()

    district_rows = (
        await session.execute(
            sa.select(StoryRow.district, sa.func.count())
            .select_from(sa.join(AlertRow, StoryRow, AlertRow.story_id == StoryRow.id))
            .where(AlertRow.status == "pending", StoryRow.district.is_not(None))
            .group_by(StoryRow.district)
            .order_by(sa.func.count().desc())
            .limit(5)
        )
    ).all()
    top_districts = [
        DistrictPendingCount(district=district, pending_count=count)
        for district, count in district_rows
        if district is not None
    ]

    return OverviewResponse(
        alerts_by_status=alerts_by_status,
        alerts_by_severity=alerts_by_severity,
        stories_active_24h=stories_active_24h,
        items_collected_24h=items_collected_24h,
        top_districts=top_districts,
    )
