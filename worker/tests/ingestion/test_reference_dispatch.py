from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from worker.app import app as celery_app
from worker.ingestion import store
from worker.ingestion.connectors.reference import ReferenceFeedConnector
from worker.ingestion.store import ReferenceArticleRecord
from worker.tasks import ingest as ingest_tasks


def _fake_reference_record(source_id: Any, *, external_suffix: str) -> ReferenceArticleRecord:
    now = datetime.now(UTC)
    return ReferenceArticleRecord(
        id=uuid4(),
        source_id=source_id,
        url=f"https://example-factcheck.test/articles/{external_suffix}",
        title=f"A fact-check article {external_suffix}",
        summary="A short summary of the fact-check.",
        language="en",
        published_at=now,
        collected_at=now,
        content_hash=f"fakehash-{external_suffix}",
        claims=[],
    )


async def test_reference_source_writes_to_reference_articles_not_raw_items(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await store.upsert_source(
        db_session,
        source_type="rss",
        name="Phase A2 test: reference dispatch source",
        url="https://example-factcheck.test/feed.xml",
        config={"role": "reference"},
    )
    await db_session.commit()

    record = _fake_reference_record(source_id, external_suffix="dispatch-1")

    async def _fake_fetch(self: ReferenceFeedConnector, since: Any) -> list[ReferenceArticleRecord]:
        return [record]

    # `_build_connector` must actually return a real `ReferenceFeedConnector`
    # instance (the dispatch in `_ingest_source_async` routes on
    # `isinstance(connector, ReferenceFeedConnector)`), so only its network
    # call is stubbed, not the whole connector.
    monkeypatch.setattr(ReferenceFeedConnector, "fetch", _fake_fetch)
    sent: list[Any] = []
    monkeypatch.setattr(celery_app, "send_task", lambda *a, **kw: sent.append((a, kw)))

    result = await ingest_tasks._ingest_source_async(source_id)
    assert result["inserted"] == 1

    # Never reached raw_items:
    raw_count = (
        await db_session.execute(
            sa.select(sa.func.count()).where(
                store.raw_items_table.c.source_id == source_id
            )
        )
    ).scalar_one()
    assert raw_count == 0

    # Did land in reference_articles:
    ref_row = (
        await db_session.execute(
            sa.select(store.reference_articles_table).where(
                store.reference_articles_table.c.source_id == source_id
            )
        )
    ).first()
    assert ref_row is not None
    assert ref_row.title == "A fact-check article dispatch-1"

    # Never handed off to enrich_item:
    assert sent == []

    # Clean up (outside the Phase A test name-prefix cleanup convention since
    # this source also owns a reference_articles row, removed by its own
    # ondelete="CASCADE" when the source row is deleted by the autouse fixture).


async def test_reference_dispatch_deduplicates_by_content_hash(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await store.upsert_source(
        db_session,
        source_type="rss",
        name="Phase A2 test: reference dedup source",
        url="https://example-factcheck.test/feed.xml",
        config={"role": "reference"},
    )
    await db_session.commit()

    record = _fake_reference_record(source_id, external_suffix="dedup-1")

    async def _fake_fetch(self: ReferenceFeedConnector, since: Any) -> list[ReferenceArticleRecord]:
        return [record]

    monkeypatch.setattr(ReferenceFeedConnector, "fetch", _fake_fetch)
    monkeypatch.setattr(celery_app, "send_task", lambda *a, **kw: None)

    first = await ingest_tasks._ingest_source_async(source_id)
    second = await ingest_tasks._ingest_source_async(source_id)
    assert first["inserted"] == 1
    assert second["inserted"] == 0  # same content_hash: ON CONFLICT DO NOTHING


async def test_build_connector_routes_rss_role_reference_to_reference_connector() -> None:
    class _Row:
        type = "rss"
        url = "https://example-factcheck.test/feed.xml"
        config = {"role": "reference"}
        id = uuid4()

    from worker.ingestion.config import IngestionSettings

    settings = IngestionSettings(tremor_testing=True)
    connector = ingest_tasks._build_connector(_Row(), settings)
    assert isinstance(connector, ReferenceFeedConnector)


async def test_build_connector_routes_plain_rss_to_rss_connector() -> None:
    class _Row:
        type = "rss"
        url = "https://example.test/feed.xml"
        config: dict[str, Any] = {}
        id = uuid4()

    from worker.ingestion.config import IngestionSettings
    from worker.ingestion.connectors.rss import RssConnector

    settings = IngestionSettings(tremor_testing=True)
    connector = ingest_tasks._build_connector(_Row(), settings)
    assert isinstance(connector, RssConnector)
