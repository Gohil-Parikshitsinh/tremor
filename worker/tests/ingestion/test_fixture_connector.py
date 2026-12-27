from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from worker.ingestion import store
from worker.ingestion.connectors.fixture import FixtureConnector, fixture_source_keys

SAMPLE_ROWS: list[dict[str, Any]] = [
    {
        "source_type": "rss",
        "source_name": "Phase A test: fixture outlet",
        "external_id": "fx-1",
        "url": "https://example.test/fx-1",
        "author_handle": "newsdesk",
        "text": "City council approves new road repair budget for next quarter",
        "language": "en",
        "published_at": "2026-01-05T06:00:00+00:00",
    },
    {
        "source_type": "reddit",
        "source_name": "Phase A test: fixture subreddit",
        "external_id": "fx-2",
        "url": "https://example.test/fx-2",
        "author_handle": "curious_user",
        # Same text as fx-1 (verbatim re-share across sources) to exercise de-dup.
        "text": "City council approves new road repair budget for next quarter",
        "language": "en",
        "published_at": "2026-01-05T06:05:00+00:00",
    },
    {
        "source_type": "rss",
        "source_name": "Phase A test: fixture outlet",
        "external_id": "fx-3",
        "url": "https://example.test/fx-3",
        "author_handle": None,
        "text": "शहर में आज सड़क मरम्मत का काम शुरू हुआ",
        "language": "hi",
        "published_at": "2026-01-05T06:10:00+00:00",
    },
]


@pytest.fixture
def fixture_file(tmp_path: Path) -> Path:
    path = tmp_path / "sample_items.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        for row in SAMPLE_ROWS:
            handle.write(json.dumps(row) + "\n")
    return path


def test_fixture_source_keys(fixture_file: Path) -> None:
    keys = fixture_source_keys(fixture_file)
    assert keys == {
        ("rss", "Phase A test: fixture outlet"),
        ("reddit", "Phase A test: fixture subreddit"),
    }


async def test_fixture_connector_builds_items_through_the_real_pipeline(
    fixture_file: Path, test_salt: str
) -> None:
    connector = FixtureConnector(path=fixture_file, salt=test_salt)
    items = await connector.fetch(datetime(1970, 1, 1, tzinfo=UTC))
    assert len(items) == 3
    assert {item.language for item in items} == {"en", "hi"}
    # Verbatim re-share across two different sources hashes identically.
    hashes = [item.content_hash for item in items]
    assert len(set(hashes)) == 2


async def test_fixture_connector_respects_since(fixture_file: Path, test_salt: str) -> None:
    connector = FixtureConnector(path=fixture_file, salt=test_salt)
    items = await connector.fetch(datetime(2026, 1, 5, 6, 6, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].external_id == "fx-3"


async def test_full_fixture_path_stores_new_items_and_dedupes(
    fixture_file: Path, test_salt: str, db_session: AsyncSession
) -> None:
    for source_type, source_name in fixture_source_keys(fixture_file):
        await store.upsert_source(db_session, source_type=source_type, name=source_name)
    await db_session.commit()

    connector = FixtureConnector(path=fixture_file, salt=test_salt)
    items = await connector.fetch(datetime(1970, 1, 1, tzinfo=UTC))
    new_ids = await store.insert_raw_items(db_session, items)
    await db_session.commit()
    # 3 built, but 2 share a content_hash -> only 2 new rows.
    assert len(new_ids) == 2

    # Re-running the exact same cycle inserts zero new rows.
    items_again = await connector.fetch(datetime(1970, 1, 1, tzinfo=UTC))
    new_ids_again = await store.insert_raw_items(db_session, items_again)
    await db_session.commit()
    assert new_ids_again == []


async def test_handoff_sends_one_enrich_task_per_new_item_none_for_duplicates(
    fixture_file: Path, test_salt: str, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from worker.app import app
    from worker.tasks import ingest as ingest_tasks

    sent: list[tuple[str, tuple[Any, ...]]] = []
    monkeypatch.setattr(
        app, "send_task", lambda name, args=(), **kw: sent.append((name, tuple(args)))
    )

    for source_type, source_name in fixture_source_keys(fixture_file):
        await store.upsert_source(db_session, source_type=source_type, name=source_name)
    await db_session.commit()

    connector = FixtureConnector(path=fixture_file, salt=test_salt)
    items = await connector.fetch(datetime(1970, 1, 1, tzinfo=UTC))
    new_ids = await store.insert_raw_items(db_session, items)
    await db_session.commit()
    ingest_tasks._send_enrich_tasks(new_ids)

    assert len(sent) == len(new_ids) == 2
    for name, args in sent:
        assert name == "worker.tasks.enrich_item"
        assert len(args) == 1
        assert isinstance(args[0], str)

    # Re-running (no new ids) sends no further enrich tasks.
    sent.clear()
    ingest_tasks._send_enrich_tasks([])
    assert sent == []


async def test_handoff_disabled_by_enrich_on_ingest_setting(
    fixture_file: Path,
    test_salt: str,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from worker.app import app
    from worker.ingestion.config import IngestionSettings
    from worker.tasks import ingest as ingest_tasks

    sent: list[Any] = []
    monkeypatch.setattr(app, "send_task", lambda *a, **kw: sent.append((a, kw)))
    monkeypatch.setattr(
        ingest_tasks,
        "get_ingestion_settings",
        lambda: IngestionSettings(enrich_on_ingest=False, tremor_testing=True),
    )

    for source_type, source_name in fixture_source_keys(fixture_file):
        await store.upsert_source(db_session, source_type=source_type, name=source_name)
    await db_session.commit()

    connector = FixtureConnector(path=fixture_file, salt=test_salt)
    items = await connector.fetch(datetime(1970, 1, 1, tzinfo=UTC))
    new_ids = await store.insert_raw_items(db_session, items)
    await db_session.commit()
    ingest_tasks._send_enrich_tasks(new_ids)

    assert sent == []
