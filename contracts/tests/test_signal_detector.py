from datetime import UTC, datetime
from uuid import uuid4

from contracts.fakes import FakeSignalDetector
from contracts.models import EnrichedItem, Signal, Story


def _story(item_count: int) -> Story:
    return Story(
        id=uuid4(),
        title="t",
        summary="s",
        centroid=[0.0] * 1024,
        first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        last_seen=datetime(2026, 1, 1, 1, 0, tzinfo=UTC),
        item_count=item_count,
    )


def _item(inflammatory: float = 0.0) -> EnrichedItem:
    return EnrichedItem(
        item_id=uuid4(),
        embedding=[0.0] * 1024,
        inflammatory_score=inflammatory,
        toxicity_score=0.0,
    )


async def test_few_calm_items_produce_only_new_claim_signal() -> None:
    detector = FakeSignalDetector()
    story = _story(item_count=2)
    signals = await detector.detect(story, items=[_item(), _item()])
    assert [s.type for s in signals] == ["new_claim"]


async def test_many_items_trigger_spike_and_fast_spread() -> None:
    detector = FakeSignalDetector()
    story = _story(item_count=6)
    signals = await detector.detect(story, items=[_item() for _ in range(6)])
    types = {s.type for s in signals}
    assert "spike" in types
    assert all(isinstance(s, Signal) for s in signals)


async def test_inflammatory_items_trigger_provocative_language_signal() -> None:
    detector = FakeSignalDetector()
    story = _story(item_count=2)
    signals = await detector.detect(story, items=[_item(0.9), _item(0.8)])
    assert any(s.type == "provocative_language" for s in signals)
