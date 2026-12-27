from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from contracts._util import content_hash, handle_hash
from contracts.interfaces import Connector
from contracts.models import RawItem, SourceType

_SAMPLE_ITEMS: list[RawItem] = [
    RawItem(
        id=uuid4(),
        source_id=uuid5(NAMESPACE_URL, "tremor:fake-source:sample-rss"),
        external_id="sample-1",
        url="https://example-news.test/articles/sample-1",
        author_handle_hash=handle_hash("newsdesk_sample"),
        text="City authorities confirm road repairs will begin on Monday near the market.",
        language="en",
        published_at=datetime(2026, 1, 1, 8, 0, tzinfo=UTC),
        collected_at=datetime(2026, 1, 1, 8, 5, tzinfo=UTC),
        content_hash=content_hash("sample-1-road-repairs"),
    ),
    RawItem(
        id=uuid4(),
        source_id=uuid5(NAMESPACE_URL, "tremor:fake-source:sample-reddit"),
        external_id="sample-2",
        url="https://reddit.example.test/r/sample/comments/sample-2",
        author_handle_hash=handle_hash("curious_user_42"),
        text="Heard the water supply in Anand got contaminated, is this true??",
        language="en",
        published_at=datetime(2026, 1, 1, 9, 0, tzinfo=UTC),
        collected_at=datetime(2026, 1, 1, 9, 5, tzinfo=UTC),
        content_hash=content_hash("sample-2-water-rumour"),
    ),
]


class FakeConnector:
    """Deterministic stand-in for a Phase A source connector.

    Satisfies the `Connector` protocol. Holds a fixed, in-memory list of RawItem
    and filters by `since` on `fetch`; never touches the network.
    """

    def __init__(self, items: list[RawItem] | None = None) -> None:
        self._items = list(items) if items is not None else list(_SAMPLE_ITEMS)

    async def fetch(self, since: datetime) -> list[RawItem]:
        return [item for item in self._items if item.published_at >= since]

    @classmethod
    def from_jsonl(cls, path: str | Path) -> FakeConnector:
        """Load items from a synthetic_items.jsonl-shaped file (see fixtures/README)."""
        items: list[RawItem] = []
        with Path(path).open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                items.append(_parse_fixture_line(json.loads(line)))
        return cls(items)


def _parse_fixture_line(row: dict[str, object]) -> RawItem:
    source_type: SourceType = row["source_type"]  # type: ignore[assignment]
    source_name = str(row["source_name"])
    source_id = uuid5(NAMESPACE_URL, f"tremor:fake-source:{source_type}:{source_name}")
    text = str(row["text"])
    published_at = datetime.fromisoformat(str(row["published_at"]))
    author_handle = str(row.get("author_handle") or "anon")
    external_id = str(row["external_id"])
    return RawItem(
        id=uuid5(NAMESPACE_URL, f"tremor:fake-item:{source_name}:{external_id}"),
        source_id=source_id,
        external_id=external_id,
        url=(str(row["url"]) if row.get("url") else None),
        author_handle_hash=handle_hash(author_handle),
        text=text,
        language=row["language"],  # type: ignore[arg-type]
        published_at=published_at,
        collected_at=published_at,
        content_hash=content_hash(f"{source_name}:{external_id}:{text}"),
    )


_: Connector = FakeConnector()
