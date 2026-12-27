from __future__ import annotations

from worker.app import _run_fake_ingestion_cycle, ping


def test_ping_task_runs_directly() -> None:
    assert ping.run() == "pong"


def test_fake_ingestion_cycle_produces_enriched_items() -> None:
    results = _run_fake_ingestion_cycle(since_hours=24 * 365 * 10)
    assert results
    assert all("embedding" in item for item in results)
    assert all("inflammatory_score" in item for item in results)
