from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from api.models.alert import Alert as AlertRow
from api.models.story import Story as StoryRow
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def two_seeded_alerts(
    db_session: AsyncSession,
) -> AsyncGenerator[tuple[AlertRow, AlertRow, StoryRow, StoryRow]]:
    now = datetime.now(UTC)
    story_low = StoryRow(
        id=uuid4(),
        title="Low risk queue test story",
        summary="low",
        centroid=[0.0] * 1024,
        district="QueueTestDistrictLow",
        first_seen=now,
        last_seen=now,
        item_count=1,
    )
    story_high = StoryRow(
        id=uuid4(),
        title="High risk queue test story",
        summary="high",
        centroid=[0.0] * 1024,
        district="QueueTestDistrictHigh",
        first_seen=now,
        last_seen=now,
        item_count=2,
    )
    db_session.add_all([story_low, story_high])
    await db_session.commit()

    alert_low = AlertRow(
        id=uuid4(),
        story_id=story_low.id,
        risk_score=0.2,
        severity="low",
        category="tension",
        status="pending",
        reasoning=[],
        evidence=[],
        created_at=now - timedelta(hours=1),
    )
    alert_high = AlertRow(
        id=uuid4(),
        story_id=story_high.id,
        risk_score=0.9,
        severity="high",
        category="rumour",
        status="pending",
        reasoning=[],
        evidence=[],
        created_at=now,
    )
    db_session.add_all([alert_low, alert_high])
    await db_session.commit()
    try:
        yield alert_low, alert_high, story_low, story_high
    finally:
        await db_session.delete(alert_low)
        await db_session.delete(alert_high)
        await db_session.delete(await db_session.get(StoryRow, story_low.id))
        await db_session.delete(await db_session.get(StoryRow, story_high.id))
        await db_session.commit()


async def test_queue_includes_story_fields_in_one_response(
    client: AsyncClient,
    two_seeded_alerts: tuple[AlertRow, AlertRow, StoryRow, StoryRow],
) -> None:
    alert_low, alert_high, story_low, story_high = two_seeded_alerts
    response = await client.get("/v1/alerts/queue", params={"district": story_high.district})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == str(alert_high.id)
    assert item["story_title"] == story_high.title
    assert item["story_district"] == story_high.district
    assert item["story_item_count"] == story_high.item_count


async def test_queue_default_sort_is_risk_desc_within_pending(
    client: AsyncClient,
    two_seeded_alerts: tuple[AlertRow, AlertRow, StoryRow, StoryRow],
) -> None:
    alert_low, alert_high, story_low, story_high = two_seeded_alerts
    response = await client.get(
        "/v1/alerts/queue", params={"status": "pending", "limit": 200}
    )
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert ids.index(str(alert_high.id)) < ids.index(str(alert_low.id))


async def test_queue_filters_by_severity(
    client: AsyncClient,
    two_seeded_alerts: tuple[AlertRow, AlertRow, StoryRow, StoryRow],
) -> None:
    alert_low, alert_high, story_low, story_high = two_seeded_alerts
    response = await client.get("/v1/alerts/queue", params={"severity": "high"})
    assert response.status_code == 200
    body = response.json()
    assert all(item["severity"] == "high" for item in body["items"])
    assert any(item["id"] == str(alert_high.id) for item in body["items"])


async def test_review_already_reviewed_returns_409(
    client: AsyncClient,
    two_seeded_alerts: tuple[AlertRow, AlertRow, StoryRow, StoryRow],
) -> None:
    alert_low, _alert_high, _story_low, _story_high = two_seeded_alerts
    first = await client.post(
        f"/v1/alerts/{alert_low.id}/review",
        json={"action": "approve", "reviewed_by": "analyst@example.test", "note": "ok"},
    )
    assert first.status_code == 200

    second = await client.post(
        f"/v1/alerts/{alert_low.id}/review",
        json={"action": "dismiss", "reviewed_by": "someone-else@example.test"},
    )
    assert second.status_code == 409


async def test_review_requires_non_empty_reviewed_by(
    client: AsyncClient,
    two_seeded_alerts: tuple[AlertRow, AlertRow, StoryRow, StoryRow],
) -> None:
    alert_low, _alert_high, _story_low, _story_high = two_seeded_alerts
    response = await client.post(
        f"/v1/alerts/{alert_low.id}/review",
        json={"action": "approve", "reviewed_by": ""},
    )
    assert response.status_code == 422


async def test_review_writes_audit_log_row(
    client: AsyncClient,
    db_session: AsyncSession,
    two_seeded_alerts: tuple[AlertRow, AlertRow, StoryRow, StoryRow],
) -> None:
    import sqlalchemy as sa
    from api.models.audit_log import AuditLog as AuditLogRow

    alert_low, _alert_high, _story_low, _story_high = two_seeded_alerts
    response = await client.post(
        f"/v1/alerts/{alert_low.id}/review",
        json={"action": "approve", "reviewed_by": "analyst@example.test", "note": "reviewed"},
    )
    assert response.status_code == 200

    rows = (
        await db_session.execute(
            sa.select(AuditLogRow).where(AuditLogRow.entity_id == alert_low.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].actor == "analyst@example.test"
    assert rows[0].action == "alert.approve"
    assert rows[0].details == {"note": "reviewed"}
