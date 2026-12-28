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


# --- Phase A2 --- `make ingest-once-free`: one live cycle over only the
# key-less sources (rss — including the Google News/YouTube-RSS/reference
# entries — gdelt, bluesky). Reddit/YouTube(Data API)/Telegram are untouched
# (they still need their own credentials, per Phase A).
_FREE_SOURCE_TYPES = ("rss", "gdelt", "bluesky")


async def _ingest_once_free() -> None:
    from worker.tasks.ingest import _ingest_source_async

    async with store.session_scope() as session:
        rows = await store.list_active_sources(session)
    free_rows = [row for row in rows if row.type in _FREE_SOURCE_TYPES]
    if not free_rows:
        print("ingest-once-free: no active key-less sources (run `make sources-sync` first)")
        return
    for row in free_rows:
        # Unlike the real `worker.tasks.ingest_source` Celery task (which
        # isolates one source's failure from the rest via its own try/except
        # — see worker/src/worker/tasks/ingest.py), this CLI calls
        # `_ingest_source_async` directly (matching `_ingest_once`'s existing
        # pattern above); catch here too so one source's live failure (e.g. a
        # provider's own WAF/outage) still lets every other source's cycle
        # run and be reported, instead of aborting the whole command.
        try:
            result = await _ingest_source_async(row.id)
            print(f"ingest-once-free: [{row.type}] {row.name!r}: {result}")
        except Exception as exc:  # noqa: BLE001 - report, don't abort the rest
            print(f"ingest-once-free: [{row.type}] {row.name!r}: FAILED: {exc!r}")


_COMMANDS = {
    "sources-sync": _sources_sync,
    "ingest-once": _ingest_once,
    "ingest-once-free": _ingest_once_free,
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
