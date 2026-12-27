from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from api.models.label import Label as LabelRow
from api.models.raw_item import RawItem as RawItemRow
from api.models.source import Source as SourceRow
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def unlabelled_item(db_session: AsyncSession) -> AsyncGenerator[RawItemRow]:
    source = SourceRow(id=uuid4(), type="rss", name="Test source for api/tests", active=True)
    db_session.add(source)
    await db_session.commit()

    item = RawItemRow(
        id=uuid4(),
        source_id=source.id,
        external_id=f"test-{uuid4()}",
        text="A synthetic test item for the labelling endpoints.",
        language="en",
        # Oldest publish time in the table, so GET /v1/labels/next (ascending
        # order) is very likely to pick this one first.
        published_at=datetime(2000, 1, 1, tzinfo=UTC),
        content_hash=f"test-hash-{uuid4()}",
    )
    db_session.add(item)
    await db_session.commit()
    try:
        yield item
    finally:
        await db_session.execute(sa.delete(LabelRow).where(LabelRow.item_id == item.id))
        await db_session.delete(item)
        await db_session.delete(source)
        await db_session.commit()


async def test_labels_next_returns_unlabelled_item(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    response = await client.get("/v1/labels/next")
    assert response.status_code == 200
    assert response.json()["id"] == str(unlabelled_item.id)


async def test_create_label_then_item_is_no_longer_next(
    client: AsyncClient, unlabelled_item: RawItemRow
) -> None:
    create_response = await client.post(
        "/v1/labels",
        json={
            "item_id": str(unlabelled_item.id),
            "label": "normal",
            "labeller": "labeller@example.test",
            "notes": "looks routine",
        },
    )
    assert create_response.status_code == 201
    assert create_response.json()["label"] == "normal"

    next_response = await client.get("/v1/labels/next")
    assert next_response.status_code in (200, 404)
    if next_response.status_code == 200:
        assert next_response.json()["id"] != str(unlabelled_item.id)
