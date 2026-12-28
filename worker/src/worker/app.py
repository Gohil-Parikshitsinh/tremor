"""Celery app skeleton.

Phase 0 ships only the queue wiring and a couple of tasks that prove it works
end to end using `contracts.fakes` — no real connector, enrichment model or
story detector. Phase A (ingestion) and Phase B (enrichment) replace the fakes
used here with real implementations of the same `contracts.interfaces`
Protocols; the task names and signatures are the contract they build against.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from celery import Celery
from contracts.fakes import FakeConnector, FakeEnricher

from worker.config import get_settings

settings = get_settings()

app = Celery("tremor", broker=settings.redis_url, backend=settings.redis_url)
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)


@app.task(name="worker.tasks.ping")
def ping() -> str:
    return "pong"


# --- Phase B: enrichment --- registers worker.tasks.enrich_item/enrich_backfill
# on this Celery app. Imported for its side effect (the @app.task decorators
# in worker.tasks.enrich); real logic lives there, not here.
from worker.tasks import enrich as _enrich_tasks  # noqa: E402, F401


@app.task(name="worker.tasks.run_fake_ingestion_cycle")
def run_fake_ingestion_cycle(since_hours: int = 48) -> list[dict[str, Any]]:
    """Fetch + enrich with the fakes; stands in for Phase A/B's real pipeline."""
    return _run_fake_ingestion_cycle(since_hours)


def _run_fake_ingestion_cycle(since_hours: int) -> list[dict[str, Any]]:
    async def _run() -> list[dict[str, Any]]:
        connector = FakeConnector()
        enricher = FakeEnricher()
        since = datetime.now(UTC) - timedelta(hours=since_hours)
        items = await connector.fetch(since=since)
        enriched = [await enricher.enrich(item) for item in items]
        return [e.model_dump(mode="json") for e in enriched]

    return asyncio.run(_run())


# --- Phase A: ingestion ---
# Registers worker.tasks.ingest's tasks (worker.tasks.ingest_source,
# worker.tasks.ingest_all, worker.tasks.ingest_fixtures_cycle) on this app, and
# schedules worker.tasks.ingest_all to run every INGEST_INTERVAL_MINUTES via
# Celery beat. See worker/src/worker/ingestion/ and docs/INGESTION.md.
import worker.tasks.ingest  # noqa: E402,F401
from worker.ingestion.config import get_ingestion_settings as _get_ingestion_settings  # noqa: E402

app.conf.beat_schedule = {
    **(app.conf.beat_schedule or {}),
    "ingest-all": {
        "task": "worker.tasks.ingest_all",
        "schedule": _get_ingestion_settings().ingest_interval_minutes * 60.0,
    },
}
# --- end Phase A: ingestion ---

# --- Phase E: story/signal detection ---
# Registers worker.tasks.assign_story/detect_signals/detect_signals_all/
# stories_backfill/merge_stories on this app. worker.tasks.assign_story runs
# on its own `stories` queue, consumed with Celery concurrency 1 (see
# docker-compose.yml's `worker-stories` service) so two workers can never
# create two stories for the same event from queue concurrency alone — the
# advisory lock in worker.tasks.assign_story is the second, stronger
# guarantee. See worker/src/worker/tasks/stories.py and docs/DETECTION.md.
import worker.tasks.stories  # noqa: E402,F401

app.conf.task_routes = {
    **(app.conf.task_routes or {}),
    "worker.tasks.assign_story": {"queue": "stories"},
}
app.conf.beat_schedule = {
    **(app.conf.beat_schedule or {}),
    "detect-signals-all": {
        "task": "worker.tasks.detect_signals_all",
        "schedule": 10 * 60.0,
    },
    "merge-stories": {
        "task": "worker.tasks.merge_stories",
        "schedule": 30 * 60.0,
    },
}
# --- end Phase E: story/signal detection ---

# --- Phase F: verification agents ---
# Registers worker.tasks.verify_story/embed_references_backfill on this app.
# worker.tasks.verify_story runs on its own `verify` queue (worker-verify
# compose service, concurrency 2) so LLM-bound verification work never
# competes with the default/stories queues. See
# worker/src/worker/tasks/verify.py and docs/AGENTS.md.
import worker.tasks.verify  # noqa: E402,F401

app.conf.task_routes = {
    **(app.conf.task_routes or {}),
    "worker.tasks.verify_story": {"queue": "verify"},
}
app.conf.beat_schedule = {
    **(app.conf.beat_schedule or {}),
    "embed-references-backfill": {
        "task": "worker.tasks.embed_references_backfill",
        "schedule": 10 * 60.0,
    },
}
# --- end Phase F: verification agents ---
