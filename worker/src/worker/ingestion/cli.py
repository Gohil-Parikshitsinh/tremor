"""`python -m worker.ingestion.cli <command>`: the three `make` targets this
phase owns (`make sources-sync`, `make ingest-once`, `make ingest-fixtures`).

Each command runs its own `asyncio.run(...)` once and exits, matching how a
Celery task invocation behaves (see `ingestion/store.py`'s `session_scope`
docstring for why no engine is cached across calls).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from worker.ingestion import store
from worker.ingestion.config import get_ingestion_settings
from worker.ingestion.sources_config import sync_sources


async def _sources_sync() -> None:
    settings = get_ingestion_settings()
    async with store.session_scope() as session:
        count = await sync_sources(session, settings.sources_yaml_path)
    print(f"sources-sync: upserted {count} sources from {settings.sources_yaml_path}")


async def _ingest_once() -> None:
    # Imported lazily: worker.tasks.ingest imports worker.app, which builds the
    # Celery app and registers the beat schedule; fine for a one-shot CLI run,
    # just avoided at module import time for anything that doesn't need it.
    from worker.tasks.ingest import _ingest_source_async, _list_active_source_ids

    source_ids = await _list_active_source_ids()
    if not source_ids:
        print("ingest-once: no active sources (run `make sources-sync` first)")
        return
    for source_id in source_ids:
        result = await _ingest_source_async(source_id)
        print(f"ingest-once: {result}")


async def _ingest_fixtures() -> None:
    from worker.tasks.ingest import _ingest_fixtures_async

    result = await _ingest_fixtures_async(None)
    print(f"ingest-fixtures: {result}")


_COMMANDS = {
    "sources-sync": _sources_sync,
    "ingest-once": _ingest_once,
    "ingest-fixtures": _ingest_fixtures,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m worker.ingestion.cli")
    parser.add_argument("command", choices=sorted(_COMMANDS))
    args = parser.parse_args(argv)

    started = datetime.now(UTC)
    asyncio.run(_COMMANDS[args.command]())
    elapsed = (datetime.now(UTC) - started).total_seconds()
    print(f"{args.command}: done in {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
