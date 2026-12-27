from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
from contracts.models import RawItem
from sqlalchemy.ext.asyncio import AsyncSession
from worker.app import app as celery_app
from worker.ingestion import store
from worker.ingestion.config import IngestionSettings
from worker.tasks import ingest as ingest_tasks


@pytest.fixture(autouse=True)
def _test_ingestion_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every task test runs with a deterministic, test-only IngestionSettings
    (no real Reddit/YouTube/Telegram credentials, author-hash salt fixed)."""
    monkeypatch.setattr(
        ingest_tasks,
        "get_ingestion_settings",
        lambda: IngestionSettings(tremor_testing=True, enrich_on_ingest=True),
    )


def test_author_hash_salt_required_outside_tests() -> None:
    settings = IngestionSettings(author_hash_salt=None, tremor_testing=False)
    with pytest.raises(RuntimeError, match="AUTHOR_HASH_SALT"):
        settings.require_author_hash_salt()


def test_author_hash_salt_optional_under_tremor_testing() -> None:
    settings = IngestionSettings(author_hash_salt=None, tremor_testing=True)
    assert settings.require_author_hash_salt()


async def test_ingest_source_not_found_is_isolated(db_session: AsyncSession) -> None:
    result = await ingest_tasks._ingest_source_async(uuid4())
    assert "error" in result


async def test_ingest_source_inactive_is_skipped(db_session: AsyncSession) -> None:
    source_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: inactive task source", active=False
    )
    await db_session.commit()
    result = await ingest_tasks._ingest_source_async(source_id)
    assert result.get("skipped") == "inactive"


async def test_ingest_source_missing_config_records_error_without_raising(
    db_session: AsyncSession,
) -> None:
    # An RSS source with no url: _build_connector returns None for it.
    source_id = await store.upsert_source(
        db_session, source_type="rss", name="Phase A test: no url source"
    )
    await db_session.commit()
    result = await ingest_tasks._ingest_source_async(source_id)
    assert result.get("error") == "missing config"

    row = await store.get_source(db_session, source_id)
    assert row is not None
    assert row.last_error == "source is missing required config fields"


async def test_ingest_source_success_updates_last_fetched_at_and_clears_error(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await store.upsert_source(
        db_session,
        source_type="rss",
        name="Phase A test: successful rss source",
        url="https://example.test/feed.xml",
    )
    await store.update_source_fetch_state(db_session, source_id, last_error="stale error")
    await db_session.commit()

    class _FakeConnector:
        etag = None
        last_modified = None

        async def fetch(self, since: Any) -> list[RawItem]:
            return []

    monkeypatch.setattr(ingest_tasks, "_build_connector", lambda row, settings: _FakeConnector())
    sent: list[Any] = []
    monkeypatch.setattr(celery_app, "send_task", lambda *a, **kw: sent.append((a, kw)))

    result = await ingest_tasks._ingest_source_async(source_id)
    assert result["fetched"] == 0
    assert result["inserted"] == 0

    row = await store.get_source(db_session, source_id)
    assert row is not None
    assert row.last_error is None
    assert row.last_fetched_at is not None
    assert row.fetch_count == 2  # once for the stale-error update, once for this success


async def test_ingest_source_stores_new_items_and_hands_off_to_enrichment(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from worker.ingestion.build import build_raw_item

    source_id = await store.upsert_source(
        db_session,
        source_type="rss",
        name="Phase A test: handoff rss source",
        url="https://example.test/feed.xml",
    )
    await db_session.commit()

    now = datetime.now(UTC)
    item = build_raw_item(
        source_id=source_id,
        external_id="handoff-1",
        url=None,
        author_handle=None,
        raw_text="A brand new routine update about road works",
        published_at=now,
        collected_at=now,
        salt="s",
    )
    assert item is not None
    new_item: RawItem = item

    class _FakeConnector:
        etag = None
        last_modified = None

        async def fetch(self, since: Any) -> list[RawItem]:
            return [new_item]

    monkeypatch.setattr(ingest_tasks, "_build_connector", lambda row, settings: _FakeConnector())
    sent: list[tuple[str, tuple[Any, ...]]] = []
    monkeypatch.setattr(
        celery_app, "send_task", lambda name, args=(), **kw: sent.append((name, tuple(args)))
    )

    result = await ingest_tasks._ingest_source_async(source_id)
    assert result["inserted"] == 1
    assert sent == [("worker.tasks.enrich_item", (str(item.id),))]


# --- The tests below call the *actual* Celery task callables (not the plain
# `_ingest_source_async`/`_list_active_source_ids` coroutines), which each do
# their own `asyncio.run(...)` internally (mirroring a real worker process).
# They must be plain sync `def`s: calling `asyncio.run()` from inside an
# already-running event loop (as an `async def` pytest-asyncio test provides)
# raises `RuntimeError: asyncio.run() cannot be called from a running event
# loop`. Each helper below opens and disposes its own short-lived engine via
# `store.session_scope()`, exactly like the task functions themselves do. ---


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_ingest_all_fans_out_one_task_per_active_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def setup() -> Any:
        async with store.session_scope() as session:
            active_id = await store.upsert_source(
                session, source_type="rss", name="Phase A test: fanout active"
            )
            await store.upsert_source(
                session, source_type="rss", name="Phase A test: fanout inactive", active=False
            )
            await session.commit()
            return active_id

    active_id = _run(setup())

    delayed: list[str] = []
    monkeypatch.setattr(
        ingest_tasks.ingest_source, "delay", lambda source_id: delayed.append(source_id)
    )

    result = ingest_tasks.ingest_all()
    assert str(active_id) in delayed
    assert result["fanned_out"] == len(delayed)


def test_one_source_erroring_does_not_affect_another(monkeypatch: pytest.MonkeyPatch) -> None:
    async def setup() -> Any:
        async with store.session_scope() as session:
            broken_id = await store.upsert_source(
                session, source_type="rss", name="Phase A test: broken source"
            )
            healthy_id = await store.upsert_source(
                session,
                source_type="rss",
                name="Phase A test: healthy source",
                url="https://example.test/feed.xml",
            )
            await session.commit()
            return broken_id, healthy_id

    broken_id, healthy_id = _run(setup())

    class _BoomConnector:
        async def fetch(self, since: Any) -> list[RawItem]:
            raise ValueError("synthetic parsing failure")

    class _OkConnector:
        etag = None
        last_modified = None

        async def fetch(self, since: Any) -> list[RawItem]:
            return []

    def fake_build_connector(row: Any, settings: Any) -> Any:
        return _BoomConnector() if row.id == broken_id else _OkConnector()

    monkeypatch.setattr(ingest_tasks, "_build_connector", fake_build_connector)
    monkeypatch.setattr(celery_app, "send_task", lambda *a, **kw: None)

    # Through the actual Celery task (not _ingest_source_async directly), so
    # its try/except isolation logic runs too.
    _ = ingest_tasks.ingest_source.apply(args=[str(broken_id)], throw=False).result
    healthy_result = ingest_tasks.ingest_source.apply(args=[str(healthy_id)], throw=False).result

    assert "error" not in healthy_result

    async def check() -> Any:
        async with store.session_scope() as session:
            return (
                await store.get_source(session, broken_id),
                await store.get_source(session, healthy_id),
            )

    broken_row, healthy_row = _run(check())
    assert broken_row is not None and broken_row.last_error is not None
    assert healthy_row is not None and healthy_row.last_error is None


def test_transient_error_is_retried_then_recorded_after_max_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def setup() -> Any:
        async with store.session_scope() as session:
            source_id = await store.upsert_source(
                session,
                source_type="rss",
                name="Phase A test: flaky source",
                url="https://example.test/feed.xml",
            )
            await session.commit()
            return source_id

    source_id = _run(setup())

    attempts = {"n": 0}

    class _FlakyConnector:
        etag = None
        last_modified = None

        async def fetch(self, since: Any) -> list[RawItem]:
            attempts["n"] += 1
            raise httpx.ConnectError("synthetic connection failure")

    monkeypatch.setattr(ingest_tasks, "_build_connector", lambda row, settings: _FlakyConnector())
    monkeypatch.setattr(celery_app, "send_task", lambda *a, **kw: None)

    ingest_tasks.ingest_source.apply(args=[str(source_id)], throw=False)

    # Celery's eager `.apply()` re-invokes the task body on each `self.retry()`
    # without real delay: one initial attempt plus `_MAX_RETRIES` retries.
    assert attempts["n"] == 1 + ingest_tasks._MAX_RETRIES

    async def check() -> Any:
        async with store.session_scope() as session:
            return await store.get_source(session, source_id)

    row = _run(check())
    assert row is not None
    assert row.last_error is not None
    assert "synthetic connection failure" in row.last_error
