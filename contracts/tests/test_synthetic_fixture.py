"""Sanity checks on fixtures/synthetic_items.jsonl, loaded the same way the
real pipeline will: through `FakeConnector.from_jsonl`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from contracts.fakes import FakeConnector
from contracts.models import Language, RawItem

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_items.jsonl"


async def _load_items() -> list[RawItem]:
    connector = FakeConnector.from_jsonl(FIXTURE_PATH)
    return await connector.fetch(since=datetime(2000, 1, 1, tzinfo=UTC))


async def test_fixture_has_two_hundred_items() -> None:
    items = await _load_items()
    assert len(items) == 200


async def test_fixture_covers_every_language() -> None:
    items = await _load_items()
    languages: set[Language] = {item.language for item in items}
    assert languages == {"en", "hi", "gu", "hinglish"}


async def test_fixture_content_hashes_are_unique() -> None:
    items = await _load_items()
    hashes = {item.content_hash for item in items}
    assert len(hashes) == len(items)


async def test_fixture_spans_about_48_hours() -> None:
    items = await _load_items()
    span = max(i.published_at for i in items) - min(i.published_at for i in items)
    assert span.total_seconds() <= 48 * 3600 + 3600  # small slack for the denial post
