"""`FixtureConnector`: replays `fixtures/synthetic_items.jsonl` through the real
normalise -> language-detect -> de-duplicate -> store path.

Satisfies `contracts.interfaces.Connector`. Unlike the other connectors (each
bound to one configured `sources` row), this one spans every distinct
`(source_type, source_name)` pair the fixture file contains, mirroring
`contracts.fakes.FakeConnector.from_jsonl`'s parsing but routing every item
through this phase's *real* `build_raw_item` (normalisation, language
detection, content hashing, author-handle hashing) instead of the fakes'
simplified stand-in. Needs no API keys: `make ingest-fixtures` is the only
Wave 1 demo path that works with nothing configured.

The task that drives this connector (`worker.tasks.ingest.ingest_fixtures_cycle`)
is responsible for upserting every `(source_type, source_name)` pair this file
references into `sources` first (via `ingestion.store.upsert_source`, keyed by
the same deterministic id `source_id_for` returns here), since `raw_items.source_id`
is a foreign key.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from contracts.models import RawItem, SourceType

from worker.ingestion.build import build_raw_item
from worker.ingestion.store import source_id_for

logger = logging.getLogger(__name__)


def iter_fixture_rows(path: str | Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def fixture_source_keys(path: str | Path) -> set[tuple[SourceType, str]]:
    """Every distinct (source_type, source_name) pair the fixture file references."""
    return {
        (row["source_type"], row["source_name"])  # type: ignore[misc]
        for row in iter_fixture_rows(path)
    }


class FixtureConnector:
    """Replays the synthetic fixture file as if it were a live multi-source feed."""

    def __init__(self, *, path: str | Path, salt: str) -> None:
        self._path = path
        self._salt = salt

    async def fetch(self, since: datetime) -> list[RawItem]:
        items: list[RawItem] = []
        dropped = 0
        for row in iter_fixture_rows(self._path):
            published_at = datetime.fromisoformat(str(row["published_at"]))
            if published_at < since:
                continue
            source_id = source_id_for(str(row["source_type"]), str(row["source_name"]))
            raw_item = build_raw_item(
                source_id=source_id,
                external_id=str(row["external_id"]),
                url=(str(row["url"]) if row.get("url") else None),
                author_handle=str(row["author_handle"]) if row.get("author_handle") else None,
                raw_text=str(row["text"]),
                published_at=published_at,
                collected_at=published_at,
                salt=self._salt,
            )
            if raw_item is None:
                dropped += 1
                continue
            items.append(raw_item)

        if dropped:
            logger.info("fixture connector dropped %d entries (unsupported language)", dropped)
        return items
