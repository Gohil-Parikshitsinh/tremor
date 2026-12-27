from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from api.models.alert import Alert as AlertRow
from api.models.story import Story as StoryRow
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def seeded_alert(db_session: AsyncSession) -> AsyncGenerator[AlertRow]:
    now = datetime.now(UTC)
    story = StoryRow(
        id=uuid4(),
        title="Test story",
        summary="A story created only for api/tests.",
        centroid=[0.0] * 1024,
        first_seen=now,
        last_seen=now,
        item_count=3,
    )
    db_session.add(story)
    await db_session.commit()

    alert = AlertRow(
        id=uuid4(),
        story_id=story.id,
        risk_score=0.8,
        severity="high",
        category="rumour",
        status="pending",
        reasoning=[],
        evidence=[],
    )
    db_session.add(alert)
    await db_session.commit()
    try:
        yield alert
    finally:
        await db_session.delete(alert)
        await db_session.delete(await db_session.get(StoryRow, story.id))
        await db_session.commit()


async def test_list_alerts_includes_seeded(client: AsyncClient, seeded_alert: AlertRow) -> None:
    response = await client.get("/v1/alerts", params={"status": "pending"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 1
    assert any(item["id"] == str(seeded_alert.id) for item in body["items"])


async def test_get_alert_by_id(client: AsyncClient, seeded_alert: AlertRow) -> None:
    response = await client.get(f"/v1/alerts/{seeded_alert.id}")
    assert response.status_code == 200
    assert response.json()["severity"] == "high"


async def test_get_alert_not_found(client: AsyncClient) -> None:
    response = await client.get(f"/v1/alerts/{uuid4()}")
    assert response.status_code == 404


async def test_review_alert_approve(client: AsyncClient, seeded_alert: AlertRow) -> None:
    response = await client.post(
        f"/v1/alerts/{seeded_alert.id}/review",
        json={"action": "approve", "reviewed_by": "analyst@example.test"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["reviewed_by"] == "analyst@example.test"


async def test_list_stories_includes_seeded(client: AsyncClient, seeded_alert: AlertRow) -> None:
    response = await client.get("/v1/stories")
    assert response.status_code == 200
    body = response.json()
    assert any(item["id"] == str(seeded_alert.story_id) for item in body["items"])


async def test_map_hotspots_excludes_story_without_area(
    client: AsyncClient, seeded_alert: AlertRow
) -> None:
    # The seeded story has no `area`, so it must not appear as a hotspot.
    response = await client.get("/v1/map/hotspots")
    assert response.status_code == 200
    assert all(h["story_id"] != str(seeded_alert.story_id) for h in response.json())
