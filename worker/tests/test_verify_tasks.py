"""Integration tests for worker.tasks.verify against the real Postgres/Redis.

Same pattern worker/tests/test_stories_tasks.py uses: insert fixture rows
directly, run the Celery task synchronously via `.run()` (no broker needed),
clean up afterwards.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from agents.config import Settings as AgentSettings
from agents.llm import LiteLLMClient
from contracts._util import deterministic_embedding
from enrichment.db import get_sessionmaker
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from worker.tasks import verify as verify_tasks
from worker.tasks.verify import embed_references_backfill, verify_story

# Same REDIS_URL env var (same default as worker.config.Settings/agents.config
# .Settings) every real task reads here uses — not an independent default, so
# this test's own lock-manipulation calls always target the same Redis the
# task under test actually connects to. See worker/tests/ingestion/conftest.py
# ::redis_url for the same pattern.
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def _insert_source(session: AsyncSession, name: str) -> UUID:
    source_id = uuid4()
    await session.execute(
        text("INSERT INTO sources (id, type, name, active) VALUES (:id, 'rss', :name, true)"),
        {"id": source_id, "name": name},
    )
    return source_id


async def _insert_story(
    session: AsyncSession, *, title: str, summary: str, district: str | None = None
) -> UUID:
    story_id = uuid4()
    centroid = "[" + ",".join("0.0" for _ in range(1024)) + "]"
    now = datetime.now(UTC)
    await session.execute(
        text(
            "INSERT INTO stories (id, title, summary, centroid, district, first_seen, "
            "last_seen, item_count) VALUES (:id, :title, :summary, CAST(:centroid AS vector), "
            ":district, :now, :now, 1)"
        ),
        {"id": story_id, "title": title, "summary": summary, "centroid": centroid,
         "district": district, "now": now},
    )
    return story_id


async def _insert_story_item(
    session: AsyncSession, story_id: UUID, source_id: UUID, text_body: str
) -> UUID:
    item_id = uuid4()
    now = datetime.now(UTC)
    await session.execute(
        text(
            "INSERT INTO raw_items (id, source_id, external_id, text, language, "
            "published_at, collected_at, content_hash) VALUES (:id, :source_id, :ext, :text, "
            "'en', :now, :now, :hash)"
        ),
        {
            "id": item_id,
            "source_id": source_id,
            "ext": f"verify-test-{item_id}",
            "text": text_body,
            "now": now,
            "hash": f"verify-test-hash-{item_id}",
        },
    )
    embedding = "[" + ",".join(repr(x) for x in deterministic_embedding(text_body)) + "]"
    await session.execute(
        text(
            "INSERT INTO enrichments (item_id, embedding, places, entities, "
            "inflammatory_score, toxicity_score, model_versions) VALUES "
            "(:item_id, CAST(:embedding AS vector), '[]'::jsonb, '[]'::jsonb, "
            "0.0, 0.0, '{}'::jsonb)"
        ),
        {"item_id": item_id, "embedding": embedding},
    )
    await session.execute(
        text("INSERT INTO story_items (story_id, item_id) VALUES (:sid, :iid)"),
        {"sid": story_id, "iid": item_id},
    )
    return item_id


async def _insert_signal(session: AsyncSession, story_id: UUID, type_: str, score: float) -> None:
    now = datetime.now(UTC)
    await session.execute(
        text(
            "INSERT INTO signals (id, story_id, type, score, window_start, window_end, details) "
            "VALUES (:id, :sid, :type, :score, :ws, :we, '{}'::jsonb)"
        ),
        {"id": uuid4(), "sid": story_id, "type": type_, "score": score, "ws": now, "we": now},
    )


async def _cleanup(session: AsyncSession, source_id: UUID, story_id: UUID) -> None:
    await session.execute(
        text(
            "DELETE FROM audit_log WHERE entity_id IN (SELECT id FROM alerts WHERE story_id = :sid)"
        ),
        {"sid": story_id},
    )
    await session.execute(
        text("DELETE FROM verification_runs WHERE story_id = :sid"), {"sid": story_id}
    )
    await session.execute(text("DELETE FROM alerts WHERE story_id = :sid"), {"sid": story_id})
    await session.execute(text("DELETE FROM signals WHERE story_id = :sid"), {"sid": story_id})
    await session.execute(
        text(
            "DELETE FROM enrichments WHERE item_id IN "
            "(SELECT item_id FROM story_items WHERE story_id = :sid)"
        ),
        {"sid": story_id},
    )
    await session.execute(
        text(
            "DELETE FROM raw_items WHERE id IN "
            "(SELECT item_id FROM story_items WHERE story_id = :sid)"
        ),
        {"sid": story_id},
    )
    await session.execute(text("DELETE FROM story_items WHERE story_id = :sid"), {"sid": story_id})
    await session.execute(text("DELETE FROM stories WHERE id = :id"), {"id": story_id})
    await session.execute(text("DELETE FROM sources WHERE id = :id"), {"id": source_id})
    await session.commit()


async def _clear_lock(story_id: UUID) -> None:
    redis = Redis.from_url(REDIS_URL)
    try:
        await redis.delete(f"tremor:verify-lock:{story_id}")
    finally:
        await redis.aclose()


async def test_verify_story_missing_story_returns_none() -> None:
    result = await asyncio.to_thread(verify_story.run, str(uuid4()))
    assert result is None


async def test_verify_story_invalid_uuid_returns_none() -> None:
    result = await asyncio.to_thread(verify_story.run, "not-a-uuid")
    assert result is None


async def test_verify_story_creates_pending_alert_and_verification_run(
    db_session: AsyncSession,
) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session,
        title="Water contamination rumour spreading from Anand",
        summary="An unconfirmed claim about contaminated water in Anand.",
        district="Anand",
    )
    await _insert_story_item(
        db_session,
        story_id,
        source_id,
        "Heard the water supply in Anand got contaminated, is this true?? "
        "People are saying don't drink tap water",
    )
    await _insert_signal(db_session, story_id, "spike", 0.9)
    await _insert_signal(db_session, story_id, "fast_spread", 0.8)
    await _insert_signal(db_session, story_id, "provocative_language", 0.85)
    await db_session.commit()

    try:
        await _clear_lock(story_id)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result is not None
        assert result["outcome"] == "alert"
        assert result["alert_id"] is not None

        alert_row = (
            await db_session.execute(
                text("SELECT status, category, risk_score FROM alerts WHERE story_id = :sid"),
                {"sid": story_id},
            )
        ).mappings().first()
        assert alert_row is not None
        assert alert_row["status"] == "pending"
        assert alert_row["category"] == "rumour"

        run_row = (
            await db_session.execute(
                text(
                    "SELECT outcome, trigger_escalation_score, reasoning, evidence, llm_calls "
                    "FROM verification_runs WHERE story_id = :sid"
                ),
                {"sid": story_id},
            )
        ).mappings().first()
        assert run_row is not None
        assert run_row["outcome"] == "alert"
        assert run_row["reasoning"]  # the full agent trace was stored

        audit_row = (
            await db_session.execute(
                text(
                    "SELECT action FROM audit_log WHERE entity_id = :id "
                    "AND action = 'alert.created'"
                ),
                {"id": result["alert_id"]},
            )
        ).first()
        assert audit_row is not None
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_is_locked_against_concurrent_runs(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session, title="Some story", summary="Some summary", district=None
    )
    await _insert_story_item(db_session, story_id, source_id, "Some routine content")
    await db_session.commit()

    redis = Redis.from_url(REDIS_URL)
    try:
        await redis.delete(f"tremor:verify-lock:{story_id}")
        await redis.set(f"tremor:verify-lock:{story_id}", "1", ex=60)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result == {"story_id": str(story_id), "skipped": "locked"}

        run_count = (
            await db_session.execute(
                text("SELECT count(*) FROM verification_runs WHERE story_id = :sid"),
                {"sid": story_id},
            )
        ).scalar_one()
        assert run_count == 0  # a skipped-for-lock run writes nothing
    finally:
        await redis.delete(f"tremor:verify-lock:{story_id}")
        await redis.aclose()
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_skips_within_min_interval_unless_score_rose(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session, title="Repeat story", summary="Repeat summary", district=None
    )
    await _insert_story_item(db_session, story_id, source_id, "Some routine content")
    await db_session.commit()

    # Seed a verification_runs row as if a run happened one minute ago.
    recent = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.execute(
        text(
            "INSERT INTO verification_runs (id, story_id, trigger_escalation_score, "
            "started_at, finished_at, outcome, reasoning, evidence, llm_calls, total_cost_usd) "
            "VALUES (:id, :sid, 0.5, :started, :started, 'dropped', '[]'::jsonb, '[]'::jsonb, "
            "'[]'::jsonb, 0)"
        ),
        {"id": uuid4(), "sid": story_id, "started": recent},
    )
    await db_session.commit()

    monkeypatch.setattr(
        verify_tasks, "get_agent_settings", lambda: AgentSettings(verify_min_interval_minutes=30)
    )

    try:
        await _clear_lock(story_id)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        # No signals -> escalation_score 0.0, which is not >= 0.5 + VERIFY_RESEND_DELTA.
        assert result == {"story_id": str(story_id), "skipped": "interval"}

        run_count = (
            await db_session.execute(
                text("SELECT count(*) FROM verification_runs WHERE story_id = :sid"),
                {"sid": story_id},
            )
        ).scalar_one()
        assert run_count == 1  # only the pre-seeded row; no new one written
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_updates_existing_pending_alert_not_duplicate(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session,
        title="Water contamination rumour spreading from Anand",
        summary="An unconfirmed claim about contaminated water in Anand.",
        district="Anand",
    )
    await _insert_story_item(
        db_session,
        story_id,
        source_id,
        "Heard the water supply in Anand got contaminated, is this true??",
    )
    await _insert_signal(db_session, story_id, "spike", 0.9)
    await _insert_signal(db_session, story_id, "fast_spread", 0.8)
    await _insert_signal(db_session, story_id, "provocative_language", 0.85)
    await db_session.commit()

    monkeypatch.setattr(
        verify_tasks, "get_agent_settings", lambda: AgentSettings(verify_min_interval_minutes=0)
    )

    try:
        await _clear_lock(story_id)
        result1 = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result1 is not None
        alert_id_1 = result1["alert_id"]

        await _clear_lock(story_id)
        result2 = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result2 is not None
        alert_id_2 = result2["alert_id"]

        assert alert_id_1 == alert_id_2  # updated in place, not duplicated

        alert_count = (
            await db_session.execute(
                text("SELECT count(*) FROM alerts WHERE story_id = :sid"), {"sid": story_id}
            )
        ).scalar_one()
        assert alert_count == 1

        reverify_count = (
            await db_session.execute(
                text(
                    "SELECT count(*) FROM audit_log WHERE entity_id = :id AND "
                    "action = 're-verified'"
                ),
                {"id": alert_id_1},
            )
        ).scalar_one()
        assert reverify_count == 1
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_background_story_is_dropped(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session,
        title="Library extends weekend hours",
        summary="Routine civic update, no disputed claim.",
        district=None,
    )
    await _insert_story_item(
        db_session, story_id, source_id, "The local library extends its weekend hours this month."
    )
    await db_session.commit()

    try:
        await _clear_lock(story_id)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result is not None
        assert result["outcome"] == "dropped"
        assert result["alert_id"] is None

        alert_count = (
            await db_session.execute(
                text("SELECT count(*) FROM alerts WHERE story_id = :sid"), {"sid": story_id}
            )
        ).scalar_one()
        assert alert_count == 0
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_failsafe_alert_when_llm_layer_fails_above_threshold(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session, title="Escalating story", summary="Escalating summary", district=None
    )
    await _insert_story_item(db_session, story_id, source_id, "Some escalating content")
    await _insert_signal(db_session, story_id, "spike", 1.0)
    await _insert_signal(db_session, story_id, "fast_spread", 1.0)
    await _insert_signal(db_session, story_id, "provocative_language", 1.0)
    await db_session.commit()

    class _AlwaysFailsLLM:
        calls: list[object] = []
        total_cost_usd = 0.0

        async def complete(self, *args: object, **kwargs: object) -> str:
            raise RuntimeError("simulated: every model unreachable")

    monkeypatch.setattr(verify_tasks, "build_llm_client", lambda *a, **kw: _AlwaysFailsLLM())
    monkeypatch.setattr(
        verify_tasks,
        "get_agent_settings",
        lambda: AgentSettings(agent_failsafe_escalation=0.8, verify_min_interval_minutes=0),
    )

    try:
        await _clear_lock(story_id)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result is not None
        assert result["outcome"] == "alert"

        alert_row = (
            await db_session.execute(
                text("SELECT status, severity, reasoning FROM alerts WHERE story_id = :sid"),
                {"sid": story_id},
            )
        ).mappings().first()
        assert alert_row is not None
        assert alert_row["status"] == "pending"
        assert alert_row["severity"] == "medium"
        assert "Automated verification failed" in alert_row["reasoning"][0]["output"]["message"]

        run_row = (
            await db_session.execute(
                text("SELECT outcome, error FROM verification_runs WHERE story_id = :sid"),
                {"sid": story_id},
            )
        ).mappings().first()
        assert run_row is not None
        assert run_row["outcome"] == "alert"
        assert run_row["error"] is not None
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_llm_failure_below_failsafe_threshold_records_error_only(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session, title="Low escalation story", summary="Low escalation summary", district=None
    )
    await _insert_story_item(db_session, story_id, source_id, "Some low-escalation content")
    await db_session.commit()  # no signals -> escalation_score 0.0

    class _AlwaysFailsLLM:
        calls: list[object] = []
        total_cost_usd = 0.0

        async def complete(self, *args: object, **kwargs: object) -> str:
            raise RuntimeError("simulated failure")

    monkeypatch.setattr(verify_tasks, "build_llm_client", lambda *a, **kw: _AlwaysFailsLLM())

    try:
        await _clear_lock(story_id)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result is not None
        assert result["outcome"] == "error"

        alert_count = (
            await db_session.execute(
                text("SELECT count(*) FROM alerts WHERE story_id = :sid"), {"sid": story_id}
            )
        ).scalar_one()
        assert alert_count == 0
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_verify_story_budget_exceeded_records_skipped_budget(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = await _insert_source(db_session, f"verify-test-source-{uuid4()}")
    story_id = await _insert_story(
        db_session, title="Budget test story", summary="Budget test summary", district=None
    )
    await _insert_story_item(db_session, story_id, source_id, "Some content")
    await db_session.commit()

    def _real_llm_with_zero_budget(*_a: object, **_kw: object) -> LiteLLMClient:
        return LiteLLMClient(
            AgentSettings(
                redis_url=REDIS_URL,
                llm_provider_model="gpt-4o-mini",  # a known-priced (paid) model
                llm_daily_budget_usd=0.0,
            )
        )

    monkeypatch.setattr(verify_tasks, "build_llm_client", _real_llm_with_zero_budget)

    try:
        await _clear_lock(story_id)
        result = await asyncio.to_thread(verify_story.run, str(story_id))
        assert result == {"story_id": str(story_id), "outcome": "skipped_budget"}

        run_row = (
            await db_session.execute(
                text("SELECT outcome, error FROM verification_runs WHERE story_id = :sid"),
                {"sid": story_id},
            )
        ).mappings().first()
        assert run_row is not None
        assert run_row["outcome"] == "skipped_budget"
        assert run_row["error"] is not None
    finally:
        await _cleanup(db_session, source_id, story_id)


async def test_embed_references_backfill_embeds_null_rows(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session, f"verify-test-refsource-{uuid4()}")
    article_id = uuid4()
    await db_session.execute(
        text(
            "INSERT INTO reference_articles (id, source_id, url, title, summary, "
            "published_at, content_hash) VALUES (:id, :sid, :url, :title, :summary, :now, :hash)"
        ),
        {
            "id": article_id,
            "sid": source_id,
            "url": "https://example.test/backfill",
            "title": "Some fact-check title",
            "summary": "Some fact-check summary text.",
            "now": datetime.now(UTC),
            "hash": f"backfill-hash-{article_id}",
        },
    )
    await db_session.commit()

    try:
        result = await asyncio.to_thread(embed_references_backfill.run, 50)
        assert result["processed"] >= 1

        row = (
            await db_session.execute(
                text(
                    "SELECT embedding IS NOT NULL AS has_embedding "
                    "FROM reference_articles WHERE id = :id"
                ),
                {"id": article_id},
            )
        ).mappings().first()
        assert row is not None
        assert row["has_embedding"] is True
    finally:
        await db_session.execute(
            text("DELETE FROM reference_articles WHERE source_id = :id"), {"id": source_id}
        )
        await db_session.execute(text("DELETE FROM sources WHERE id = :id"), {"id": source_id})
        await db_session.commit()
