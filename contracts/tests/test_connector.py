from datetime import UTC, datetime
from pathlib import Path

from contracts.fakes import FakeConnector
from contracts.models import RawItem


async def test_fetch_returns_valid_raw_items() -> None:
    connector = FakeConnector()
    items = await connector.fetch(since=datetime(2020, 1, 1, tzinfo=UTC))
    assert items
    assert all(isinstance(item, RawItem) for item in items)


async def test_fetch_filters_by_since() -> None:
    connector = FakeConnector()
    future = datetime(2099, 1, 1, tzinfo=UTC)
    assert await connector.fetch(since=future) == []


async def test_from_jsonl_round_trip(tmp_path: Path) -> None:
    fixture = tmp_path / "items.jsonl"
    fixture.write_text(
        '{"source_type": "reddit", "source_name": "r/sample", "external_id": "abc123", '
        '"url": "https://reddit.example.test/abc123", "author_handle": "test_user", '
        '"text": "Sample synthetic post text.", "language": "en", '
        '"published_at": "2026-01-01T12:00:00+00:00"}\n'
    )
    connector = FakeConnector.from_jsonl(fixture)
    items = await connector.fetch(since=datetime(2020, 1, 1, tzinfo=UTC))
    assert len(items) == 1
    assert items[0].text == "Sample synthetic post text."
    assert items[0].author_handle_hash != "test_user"
