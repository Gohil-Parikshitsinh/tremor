"""Celery tasks for Phase F: verification agents.

Registers:

- `worker.tasks.verify_story(story_id: str)` — the task Phase E's
  `worker.tasks.detect_signals` sends by name once a story's escalation score
  crosses `VERIFY_THRESHOLD` (see `docs/DETECTION.md`). Runs on its own
  `verify` queue (`worker-verify` compose service, concurrency 2). Loads the
  story's context (items, signals, current escalation score — recomputed
  here via `detection.escalation.compute_escalation_score`, the same
  function Phase E uses, so a retuned formula is never silently stale here),
  runs the real `agents.graph.run_verification` LangGraph, then creates or
  updates an `Alert` (at most one `pending` alert per story) and always
  writes a `verification_runs` row — see docs/AGENTS.md.
- `worker.tasks.embed_references_backfill(limit: int)` — beat (every 10
  min), embeds `reference_articles` rows with no `embedding` yet, using
  Phase B's real embedder (`enrichment.enricher.build_embedder`, imported,
  never copied).

Idempotent against double-firing: a Redis lock per story
(`tremor:verify-lock:<story_id>`) means two verifications of the same story
never run concurrently, and a story verified less than
`VERIFY_MIN_INTERVAL_MINUTES` ago is skipped unless its escalation score has
since risen by `VERIFY_RESEND_DELTA` (own check, against this task's own
`verification_runs` history — independent of Phase E's own resend-dedup for
*sending* `verify_story` in the first place).

Talks to Postgres directly via `enrichment.db`'s engine/session (plain SQL,
same pattern `worker.tasks.enrich`/`worker.tasks.stories` use) and to Redis
directly for the per-story lock. Never imports `litellm` directly — only
`agents.llm` does (see docs/DECISIONS.md PF-001).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from agents.config import Settings as AgentSettings
from agents.config import get_settings as get_agent_settings
from agents.evidence import ReferenceEvidenceSearch
from agents.graph import run_verification
from agents.llm import LLMBudgetExceeded, build_llm_client
from contracts.models import AlertCategory, RawItem, Signal, Story
from detection.escalation import compute_escalation_score
from enrichment.db import create_scoped_sessionmaker
from enrichment.enricher import build_embedder
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app import app

logger = logging.getLogger(__name__)

_LOCK_TTL_SECONDS = 600  # safety net if a worker dies mid-run without releasing
_CONFLICT_SIGNAL_TYPES = frozenset({"fast_spread", "provocative_language"})


def _json_dumps(value: Any) -> str:
    return json.dumps(value, default=str)


# --- loading context ---


async def _load_story(session: AsyncSession, story_id: UUID) -> Story | None:
    result = await session.execute(
        text(
            "SELECT id, title, summary, centroid::text AS centroid_text, "
            "ST_X(area::geometry) AS area_lon, ST_Y(area::geometry) AS area_lat, "
            "district, first_seen, last_seen, item_count FROM stories WHERE id = :id"
        ),
        {"id": story_id},
    )
    row = result.mappings().first()
    if row is None:
        return None
    centroid = [float(x) for x in row["centroid_text"].strip("[]").split(",") if x]
    area = (row["area_lon"], row["area_lat"]) if row["area_lon"] is not None else None
    return Story(
        id=row["id"],
        title=row["title"],
        summary=row["summary"],
        centroid=centroid,
        area=area,
        district=row["district"],
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        item_count=row["item_count"],
    )


async def _load_signals(session: AsyncSession, story_id: UUID) -> list[Signal]:
    result = await session.execute(
        text(
            "SELECT id, story_id, type, score, window_start, window_end, details "
            "FROM signals WHERE story_id = :story_id"
        ),
        {"story_id": story_id},
    )
    return [Signal(**dict(row)) for row in result.mappings().all()]


async def _load_items_and_embeddings(
    session: AsyncSession, story_id: UUID
) -> tuple[list[RawItem], dict[str, list[float]]]:
    """Joins `story_items` -> `raw_items`/`enrichments`. Deliberately selects
    only the columns `RawItem` needs (never a handle/username) — see
    docs/AGENTS.md "No personal data"; `author_handle_hash` is loaded (the
    model requires it) but `agents.graph.load_context` never forwards it
    into any prompt."""
    result = await session.execute(
        text(
            "SELECT r.id, r.source_id, r.external_id, r.url, r.author_handle_hash, r.text, "
            "r.language, r.published_at, r.collected_at, r.content_hash, "
            "e.embedding::text AS embedding_text "
            "FROM story_items si "
            "JOIN raw_items r ON r.id = si.item_id "
            "LEFT JOIN enrichments e ON e.item_id = si.item_id "
            "WHERE si.story_id = :story_id"
        ),
        {"story_id": story_id},
    )
    items: list[RawItem] = []
    embeddings: dict[str, list[float]] = {}
    for row in result.mappings().all():
        items.append(
            RawItem(
                id=row["id"],
                source_id=row["source_id"],
                external_id=row["external_id"],
                url=row["url"],
                author_handle_hash=row["author_handle_hash"],
                text=row["text"],
                language=row["language"],
                published_at=row["published_at"],
                collected_at=row["collected_at"],
                content_hash=row["content_hash"],
            )
        )
        if row["embedding_text"]:
            embeddings[str(row["id"])] = [
                float(x) for x in row["embedding_text"].strip("[]").split(",") if x
            ]
    return items, embeddings


# --- locking / resend gating ---


async def _acquire_lock(redis: Redis, story_id: UUID) -> bool:
    key = f"tremor:verify-lock:{story_id}"
    return bool(await redis.set(key, "1", nx=True, ex=_LOCK_TTL_SECONDS))


async def _release_lock(redis: Redis, story_id: UUID) -> None:
    await redis.delete(f"tremor:verify-lock:{story_id}")


async def _last_run(
    session: AsyncSession, story_id: UUID
) -> dict[str, Any] | None:
    result = await session.execute(
        text(
            "SELECT started_at, trigger_escalation_score, alert_id FROM verification_runs "
            "WHERE story_id = :story_id ORDER BY started_at DESC LIMIT 1"
        ),
        {"story_id": story_id},
    )
    row = result.mappings().first()
    return dict(row) if row is not None else None


def _should_skip_for_interval(
    last_run: dict[str, Any] | None, escalation_score: float, settings: AgentSettings, now: datetime
) -> bool:
    if last_run is None:
        return False
    elapsed_minutes = (now - last_run["started_at"]).total_seconds() / 60.0
    if elapsed_minutes >= settings.verify_min_interval_minutes:
        return False
    prior_score = float(last_run["trigger_escalation_score"])
    return escalation_score < prior_score + settings.verify_resend_delta


# --- alert create/update ---


async def _latest_alert(session: AsyncSession, story_id: UUID) -> dict[str, Any] | None:
    result = await session.execute(
        text(
            "SELECT id, status FROM alerts WHERE story_id = :story_id "
            "ORDER BY created_at DESC LIMIT 1"
        ),
        {"story_id": story_id},
    )
    row = result.mappings().first()
    return dict(row) if row is not None else None


async def _trigger_escalation_of_run_for_alert(
    session: AsyncSession, alert_id: UUID
) -> float | None:
    result = await session.execute(
        text(
            "SELECT trigger_escalation_score FROM verification_runs "
            "WHERE alert_id = :alert_id ORDER BY started_at DESC LIMIT 1"
        ),
        {"alert_id": alert_id},
    )
    row = result.first()
    return float(row[0]) if row is not None else None


async def _insert_alert(
    session: AsyncSession,
    *,
    story_id: UUID,
    risk_score: float,
    severity: str,
    category: str,
    reasoning: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
) -> UUID:
    alert_id = uuid4()
    await session.execute(
        text(
            "INSERT INTO alerts (id, story_id, risk_score, severity, category, status, "
            "reasoning, evidence) VALUES (:id, :story_id, :risk_score, :severity, :category, "
            "'pending', CAST(:reasoning AS jsonb), CAST(:evidence AS jsonb))"
        ),
        {
            "id": alert_id,
            "story_id": story_id,
            "risk_score": risk_score,
            "severity": severity,
            "category": category,
            "reasoning": _json_dumps(reasoning),
            "evidence": _json_dumps(evidence),
        },
    )
    await session.execute(
        text(
            "INSERT INTO audit_log (id, actor, action, entity_type, entity_id, details) "
            "VALUES (gen_random_uuid(), 'worker.tasks.verify_story', 'alert.created', "
            "'alert', :id, CAST(:details AS jsonb))"
        ),
        {"id": alert_id, "details": _json_dumps({"story_id": str(story_id)})},
    )
    return alert_id


async def _update_alert(
    session: AsyncSession,
    *,
    alert_id: UUID,
    risk_score: float,
    severity: str,
    category: str,
    reasoning: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
) -> None:
    await session.execute(
        text(
            "UPDATE alerts SET risk_score = :risk_score, severity = :severity, "
            "category = :category, reasoning = CAST(:reasoning AS jsonb), "
            "evidence = CAST(:evidence AS jsonb) WHERE id = :id"
        ),
        {
            "id": alert_id,
            "risk_score": risk_score,
            "severity": severity,
            "category": category,
            "reasoning": _json_dumps(reasoning),
            "evidence": _json_dumps(evidence),
        },
    )
    await session.execute(
        text(
            "INSERT INTO audit_log (id, actor, action, entity_type, entity_id, details) "
            "VALUES (gen_random_uuid(), 'worker.tasks.verify_story', 're-verified', "
            "'alert', :id, '{}'::jsonb)"
        ),
        {"id": alert_id},
    )


async def _insert_verification_run(
    session: AsyncSession,
    *,
    story_id: UUID,
    trigger_escalation_score: float,
    started_at: datetime,
    finished_at: datetime,
    outcome: str,
    alert_id: UUID | None,
    risk_score: float | None,
    drop_reason: str | None,
    reasoning: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    llm_calls: list[dict[str, Any]],
    total_cost_usd: float,
    error: str | None,
) -> UUID:
    run_id = uuid4()
    await session.execute(
        text(
            "INSERT INTO verification_runs (id, story_id, trigger_escalation_score, "
            "started_at, finished_at, outcome, alert_id, risk_score, drop_reason, "
            "reasoning, evidence, llm_calls, total_cost_usd, error) VALUES "
            "(:id, :story_id, :trigger_escalation_score, :started_at, :finished_at, "
            ":outcome, :alert_id, :risk_score, :drop_reason, CAST(:reasoning AS jsonb), "
            "CAST(:evidence AS jsonb), CAST(:llm_calls AS jsonb), :total_cost_usd, :error)"
        ),
        {
            "id": run_id,
            "story_id": story_id,
            "trigger_escalation_score": trigger_escalation_score,
            "started_at": started_at,
            "finished_at": finished_at,
            "outcome": outcome,
            "alert_id": alert_id,
            "risk_score": risk_score,
            "drop_reason": drop_reason,
            "reasoning": _json_dumps(reasoning),
            "evidence": _json_dumps(evidence),
            "llm_calls": _json_dumps(llm_calls),
            "total_cost_usd": total_cost_usd,
            "error": error,
        },
    )
    return run_id


def _failsafe_category(signals: list[Signal]) -> AlertCategory:
    signal_types = {s.type for s in signals}
    return "tension" if signal_types & _CONFLICT_SIGNAL_TYPES else "rumour"


def _failsafe_step(reason: str) -> dict[str, Any]:
    return {
        "agent": "worker.tasks.verify_story",
        "action": "failsafe_alert",
        "input": {},
        "output": {"message": f"Automated verification failed: {reason}. Review manually."},
        "timestamp": datetime.now(UTC).isoformat(),
    }


# --- main task body ---


async def _verify_story_async(story_id: str) -> dict[str, Any] | None:
    try:
        parsed_id = UUID(story_id)
    except ValueError:
        logger.warning("verify_story: %r is not a valid UUID, skipping", story_id)
        return None

    agent_settings = get_agent_settings()
    redis = Redis.from_url(agent_settings.redis_url)
    if not await _acquire_lock(redis, parsed_id):
        logger.info("verify_story: %s already being verified, skipping", story_id)
        await redis.aclose()
        return {"story_id": story_id, "skipped": "locked"}

    try:
        engine, sessionmaker = create_scoped_sessionmaker()
        try:
            async with sessionmaker() as session:
                story = await _load_story(session, parsed_id)
                if story is None:
                    logger.info("verify_story: story %s not found, skipping", story_id)
                    return None
                signals = await _load_signals(session, parsed_id)
                items, embeddings = await _load_items_and_embeddings(session, parsed_id)
                escalation_score = compute_escalation_score(signals)

                now = datetime.now(UTC)
                last_run = await _last_run(session, parsed_id)
                if _should_skip_for_interval(last_run, escalation_score, agent_settings, now):
                    logger.info(
                        "verify_story: %s verified recently with no meaningful score rise, "
                        "skipping",
                        story_id,
                    )
                    return {"story_id": story_id, "skipped": "interval"}

            started_at = datetime.now(UTC)
            llm_client = build_llm_client(agent_settings)
            evidence_search = ReferenceEvidenceSearch(
                build_embedder(), database_url=agent_settings.database_url
            )

            try:
                candidate = await run_verification(
                    story,
                    raw_items=items,
                    signals=signals,
                    escalation_score=escalation_score,
                    item_embeddings=embeddings,
                    districts=[story.district] if story.district else [],
                    llm_client=llm_client,
                    evidence_search=evidence_search,
                    settings=agent_settings,
                )
            except LLMBudgetExceeded as exc:
                return await _record_budget_skip(
                    sessionmaker, parsed_id, escalation_score, started_at, str(exc)
                )
            except Exception as exc:  # noqa: BLE001 - any LLM-layer failure triggers the fail-safe path
                return await _record_llm_failure(
                    sessionmaker,
                    parsed_id,
                    escalation_score,
                    signals,
                    started_at,
                    str(exc),
                    agent_settings,
                )

            llm_calls = [c.to_dict() for c in getattr(llm_client, "calls", [])]
            total_cost = float(getattr(llm_client, "total_cost_usd", 0.0))
            finished_at = datetime.now(UTC)
            reasoning_dicts = [s.model_dump(mode="json") for s in candidate.reasoning]
            evidence_dicts = [e.model_dump(mode="json") for e in candidate.evidence]

            async with sessionmaker() as session:
                if candidate.risk_score >= agent_settings.alert_min_risk:
                    outcome, alert_id, drop_reason = await _create_or_update_alert(
                        session, candidate, agent_settings, escalation_score
                    )
                else:
                    outcome, alert_id = "dropped", None
                    drop_reason = _last_reasoning_message(candidate.reasoning)

                await _insert_verification_run(
                    session,
                    story_id=parsed_id,
                    trigger_escalation_score=escalation_score,
                    started_at=started_at,
                    finished_at=finished_at,
                    outcome=outcome,
                    alert_id=alert_id,
                    risk_score=candidate.risk_score,
                    drop_reason=drop_reason,
                    reasoning=reasoning_dicts,
                    evidence=evidence_dicts,
                    llm_calls=llm_calls,
                    total_cost_usd=total_cost,
                    error=None,
                )
                await session.commit()

            return {
                "story_id": story_id,
                "outcome": outcome,
                "risk_score": candidate.risk_score,
                "alert_id": str(alert_id) if alert_id else None,
            }
        finally:
            await engine.dispose()
    finally:
        await _release_lock(redis, parsed_id)
        await redis.aclose()


def _last_reasoning_message(reasoning: list[Any]) -> str | None:
    if not reasoning:
        return None
    last = reasoning[-1]
    output = last.output if hasattr(last, "output") else last.get("output", {})
    return str(output.get("reason")) if isinstance(output, dict) and "reason" in output else None


async def _create_or_update_alert(
    session: AsyncSession,
    candidate: Any,
    settings: AgentSettings,
    escalation_score: float,
) -> tuple[str, UUID | None, str | None]:
    reasoning_dicts = [s.model_dump(mode="json") for s in candidate.reasoning]
    evidence_dicts = [e.model_dump(mode="json") for e in candidate.evidence]
    existing = await _latest_alert(session, candidate.story_id)

    if existing is None:
        alert_id = await _insert_alert(
            session,
            story_id=candidate.story_id,
            risk_score=candidate.risk_score,
            severity=candidate.severity,
            category=candidate.category,
            reasoning=reasoning_dicts,
            evidence=evidence_dicts,
        )
        return "alert", alert_id, None

    if existing["status"] == "pending":
        await _update_alert(
            session,
            alert_id=existing["id"],
            risk_score=candidate.risk_score,
            severity=candidate.severity,
            category=candidate.category,
            reasoning=reasoning_dicts,
            evidence=evidence_dicts,
        )
        return "alert", existing["id"], None

    # Already reviewed (approved/dismissed): only open a new one if the
    # escalation score has risen meaningfully since the run that produced
    # the reviewed alert — otherwise this is a repeat of what the analyst
    # already decided on, not news.
    prior_trigger = await _trigger_escalation_of_run_for_alert(session, existing["id"])
    resend_floor = (prior_trigger or 0.0) + settings.verify_resend_delta
    if prior_trigger is not None and escalation_score >= resend_floor:
        alert_id = await _insert_alert(
            session,
            story_id=candidate.story_id,
            risk_score=candidate.risk_score,
            severity=candidate.severity,
            category=candidate.category,
            reasoning=reasoning_dicts,
            evidence=evidence_dicts,
        )
        return "alert", alert_id, None

    return (
        "dropped",
        None,
        "risk_score crossed ALERT_MIN_RISK but the story's last alert was already reviewed "
        "and the escalation score hasn't risen by VERIFY_RESEND_DELTA since",
    )


async def _record_budget_skip(
    sessionmaker: Any,
    story_id: UUID,
    escalation_score: float,
    started_at: datetime,
    error: str,
) -> dict[str, Any]:
    async with sessionmaker() as session:
        await _insert_verification_run(
            session,
            story_id=story_id,
            trigger_escalation_score=escalation_score,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            outcome="skipped_budget",
            alert_id=None,
            risk_score=None,
            drop_reason=None,
            reasoning=[],
            evidence=[],
            llm_calls=[],
            total_cost_usd=0.0,
            error=error,
        )
        await session.commit()
    logger.warning("verify_story: %s skipped, LLM budget exhausted (%s)", story_id, error)
    return {"story_id": str(story_id), "outcome": "skipped_budget"}


async def _record_llm_failure(
    sessionmaker: Any,
    story_id: UUID,
    escalation_score: float,
    signals: list[Signal],
    started_at: datetime,
    error: str,
    settings: AgentSettings,
) -> dict[str, Any]:
    """Fail safe, not silent: below `AGENT_FAILSAFE_ESCALATION` this is just
    an `error` run (nothing for the analyst to see); at or above it, still
    raise a pending alert so a genuinely escalating story is never dropped
    just because the LLM layer is down — see docs/AGENTS.md "Fail safe"."""
    async with sessionmaker() as session:
        alert_id: UUID | None = None
        outcome = "error"
        if escalation_score >= settings.agent_failsafe_escalation:
            reasoning = [_failsafe_step(error)]
            category = _failsafe_category(signals)
            alert_id = await _insert_alert(
                session,
                story_id=story_id,
                risk_score=escalation_score,
                severity="medium",
                category=category,
                reasoning=reasoning,
                evidence=[],
            )
            outcome = "alert"
        await _insert_verification_run(
            session,
            story_id=story_id,
            trigger_escalation_score=escalation_score,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            outcome=outcome,
            alert_id=alert_id,
            risk_score=escalation_score if alert_id else None,
            drop_reason=None if alert_id else "LLM layer failed entirely below failsafe escalation",
            reasoning=[_failsafe_step(error)] if alert_id else [],
            evidence=[],
            llm_calls=[],
            total_cost_usd=0.0,
            error=error,
        )
        await session.commit()
    logger.error("verify_story: %s LLM layer failed (%s); outcome=%s", story_id, error, outcome)
    return {"story_id": str(story_id), "outcome": outcome}


# --- embed_references_backfill ---

_REFERENCE_BACKFILL_BATCH_SIZE = 25


async def _embed_references_backfill_async(limit: int) -> dict[str, Any]:
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker() as session:
            result = await session.execute(
                text(
                    "SELECT id, title, summary FROM reference_articles "
                    "WHERE embedding IS NULL ORDER BY published_at ASC LIMIT :limit"
                ),
                {"limit": limit},
            )
            rows = [dict(row) for row in result.mappings().all()]

        embedder = build_embedder()
        processed = 0
        for batch_start in range(0, len(rows), _REFERENCE_BACKFILL_BATCH_SIZE):
            batch = rows[batch_start : batch_start + _REFERENCE_BACKFILL_BATCH_SIZE]
            texts = [f"{row['title']} {row.get('summary') or ''}".strip() for row in batch]
            vectors = await embedder.embed_batch(texts)
            async with sessionmaker() as session:
                for row, vector in zip(batch, vectors, strict=True):
                    embedding_literal = "[" + ",".join(repr(float(x)) for x in vector) + "]"
                    await session.execute(
                        text(
                            "UPDATE reference_articles SET embedding = CAST(:embedding AS vector) "
                            "WHERE id = :id"
                        ),
                        {"id": row["id"], "embedding": embedding_literal},
                    )
                    processed += 1
                await session.commit()
        return {"processed": processed, "requested_limit": limit}
    finally:
        await engine.dispose()


# --- task registration ---


@app.task(name="worker.tasks.verify_story")
def verify_story(story_id: str) -> dict[str, Any] | None:
    return asyncio.run(_verify_story_async(story_id))


@app.task(name="worker.tasks.embed_references_backfill")
def embed_references_backfill(limit: int = 200) -> dict[str, Any]:
    return asyncio.run(_embed_references_backfill_async(limit))
