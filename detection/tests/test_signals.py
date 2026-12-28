from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from contracts._util import deterministic_embedding
from contracts.models import EnrichedItem, Entity, Place, Story
from detection.config import Settings
from detection.signals import WindowSignalDetector

T0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _item(
    tag: str,
    *,
    inflammatory: float = 0.0,
    district: str | None = None,
    entities: list[Entity] | None = None,
) -> EnrichedItem:
    return EnrichedItem(
        item_id=uuid4(),
        embedding=deterministic_embedding(tag),
        places=[Place(name=district, kind="district", district=district)] if district else [],
        inflammatory_score=inflammatory,
        toxicity_score=0.0,
        entities=entities or [],
    )


def _story(*, centroid_text: str = "seed", first_seen: datetime = T0, item_count: int = 1) -> Story:
    return Story(
        id=uuid4(),
        title="T",
        summary="S",
        centroid=deterministic_embedding(centroid_text),
        first_seen=first_seen,
        last_seen=first_seen,
        item_count=item_count,
    )


def _times(items: list[EnrichedItem], at: list[datetime]) -> dict[UUID, datetime]:
    return {item.item_id: t for item, t in zip(items, at, strict=True)}


async def test_detect_requires_published_at_and_now() -> None:
    detector = WindowSignalDetector()
    with pytest.raises(ValueError):
        await detector.detect(_story(), [])


# --- spike ---


async def test_spike_fires_on_burst_above_baseline() -> None:
    settings = Settings(signal_window_minutes=60, signal_spike_min_count=3, signal_spike_ratio=2.0)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=10), item_count=5)
    now = T0
    earlier = [_item(f"e{i}") for i in range(2)]  # 2 items over 9 hours = low baseline rate
    earlier_times = [T0 - timedelta(hours=9), T0 - timedelta(hours=8)]
    recent = [_item(f"r{i}") for i in range(4)]  # 4 items in the last hour
    recent_times = [now - timedelta(minutes=m) for m in (5, 15, 25, 45)]
    items = earlier + recent
    times = _times(items, earlier_times + recent_times)

    signals = await detector.detect(story, items, published_at=times, now=now)
    spike = next((s for s in signals if s.type == "spike"), None)
    assert spike is not None
    assert spike.details["window_count"] == 4
    assert 0.0 < spike.score <= 1.0


async def test_spike_does_not_fire_below_minimum_count() -> None:
    settings = Settings(signal_window_minutes=60, signal_spike_min_count=5)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=5))
    items = [_item(f"r{i}") for i in range(2)]
    times = _times(items, [T0 - timedelta(minutes=10), T0 - timedelta(minutes=5)])
    signals = await detector.detect(story, items, published_at=times, now=T0)
    assert not any(s.type == "spike" for s in signals)


async def test_spike_uses_district_baseline_for_young_story() -> None:
    settings = Settings(signal_window_minutes=60, signal_spike_min_count=2, signal_spike_ratio=1.5)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(minutes=30))  # too young to have its own baseline
    items = [_item(f"r{i}") for i in range(3)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 20)])
    signals_no_baseline = await detector.detect(story, items, published_at=times, now=T0)
    signals_with_baseline = await detector.detect(
        story, items, published_at=times, now=T0, district_baseline_rate=0.01
    )
    spike_with = next(s for s in signals_with_baseline if s.type == "spike")
    assert spike_with.details["used_district_baseline"] is True
    assert any(s.type == "spike" for s in signals_no_baseline)  # baseline_rate=0 -> ratio=inf


# --- fast_spread ---


async def test_fast_spread_fires_when_enough_districts_reached_quickly() -> None:
    settings = Settings(spread_window_hours=6, spread_min_districts=3)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0)
    items = [_item(f"i{i}", district=d) for i, d in enumerate(["Anand", "Vadodara", "Bharuch"])]
    times = _times(items, [T0, T0 + timedelta(hours=1), T0 + timedelta(hours=3)])
    signals = await detector.detect(story, items, published_at=times, now=T0 + timedelta(hours=4))
    spread = next((s for s in signals if s.type == "fast_spread"), None)
    assert spread is not None
    assert spread.details["distinct_districts"] == 3
    assert spread.details["districts_in_order"] == ["Anand", "Vadodara", "Bharuch"]


async def test_fast_spread_does_not_count_districts_outside_window() -> None:
    settings = Settings(spread_window_hours=2, spread_min_districts=3)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0)
    items = [_item(f"i{i}", district=d) for i, d in enumerate(["Anand", "Vadodara", "Bharuch"])]
    # Bharuch only reached at hour 5, outside the 2h spread window.
    times = _times(items, [T0, T0 + timedelta(hours=1), T0 + timedelta(hours=5)])
    signals = await detector.detect(story, items, published_at=times, now=T0 + timedelta(hours=6))
    assert not any(s.type == "fast_spread" for s in signals)


# --- provocative_language ---


async def test_provocative_language_fires_on_high_quartile() -> None:
    settings = Settings(
        provocative_min_items=5, provocative_score_floor=0.5, provocative_quartile=0.75
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=1))
    scores = [0.9, 0.85, 0.8, 0.2, 0.1]
    items = [_item(f"i{i}", inflammatory=s) for i, s in enumerate(scores)]
    times = _times(items, [T0] * len(items))
    signals = await detector.detect(story, items, published_at=times, now=T0)
    prov = next((s for s in signals if s.type == "provocative_language"), None)
    assert prov is not None
    assert prov.details["item_count"] == 5


async def test_provocative_language_does_not_fire_on_single_angry_post() -> None:
    settings = Settings(provocative_min_items=5, provocative_score_floor=0.5)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0)
    items = [_item("angry", inflammatory=0.95)]
    times = _times(items, [T0])
    signals = await detector.detect(story, items, published_at=times, now=T0)
    assert not any(s.type == "provocative_language" for s in signals)


async def test_provocative_language_does_not_fire_below_floor() -> None:
    settings = Settings(provocative_min_items=3, provocative_score_floor=0.9)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0)
    items = [_item(f"i{i}", inflammatory=0.3) for i in range(5)]
    times = _times(items, [T0] * len(items))
    signals = await detector.detect(story, items, published_at=times, now=T0)
    assert not any(s.type == "provocative_language" for s in signals)


# --- new_claim ---


async def test_new_claim_fires_for_novel_story_within_window() -> None:
    settings = Settings(
        new_claim_min_items=3, new_claim_hours=6, new_claim_similarity_ceiling=0.5
    )
    detector = WindowSignalDetector(settings)
    story = _story(centroid_text="brand new topic never seen", first_seen=T0, item_count=3)
    older = _story(
        centroid_text="completely different older topic", first_seen=T0 - timedelta(days=1)
    )
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0] * 3)
    signals = await detector.detect(
        story, items, published_at=times, now=T0 + timedelta(hours=1), older_stories=[older]
    )
    nc = next((s for s in signals if s.type == "new_claim"), None)
    assert nc is not None
    assert nc.details["nearest_older_story_id"] == str(older.id)


async def test_new_claim_does_not_fire_when_similar_to_older_story() -> None:
    settings = Settings(new_claim_min_items=3, new_claim_hours=6, new_claim_similarity_ceiling=0.9)
    detector = WindowSignalDetector(settings)
    same_text = "the exact same recurring claim"
    story = _story(centroid_text=same_text, first_seen=T0, item_count=3)
    older = _story(centroid_text=same_text, first_seen=T0 - timedelta(days=2))
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0] * 3)
    signals = await detector.detect(
        story, items, published_at=times, now=T0, older_stories=[older]
    )
    assert not any(s.type == "new_claim" for s in signals)


async def test_new_claim_does_not_fire_outside_time_window() -> None:
    settings = Settings(new_claim_min_items=3, new_claim_hours=1)
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0, item_count=3)
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0] * 3)
    signals = await detector.detect(
        story, items, published_at=times, now=T0 + timedelta(hours=5), older_stories=[]
    )
    assert not any(s.type == "new_claim" for s in signals)


async def test_new_claim_ignores_older_stories_outside_lookback() -> None:
    settings = Settings(
        new_claim_min_items=3, new_claim_hours=6, new_claim_lookback_days=7,
        new_claim_similarity_ceiling=0.9,
    )
    detector = WindowSignalDetector(settings)
    same_text = "recurring claim text"
    story = _story(centroid_text=same_text, first_seen=T0, item_count=3)
    too_old = _story(centroid_text=same_text, first_seen=T0 - timedelta(days=30))
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0] * 3)
    signals = await detector.detect(
        story, items, published_at=times, now=T0, older_stories=[too_old]
    )
    # too_old is outside the lookback window, so it must not suppress new_claim
    assert any(s.type == "new_claim" for s in signals)


# --- score range ---


# --- Phase E2: minimum story size ---


async def test_no_signal_at_all_below_minimum_story_size() -> None:
    settings = Settings(
        signal_min_story_items=5,
        signal_window_minutes=60,
        signal_spike_min_count=2,
        spread_min_districts=1,
        provocative_min_items=1,
        provocative_score_floor=0.0,
        new_claim_min_items=1,
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=1), item_count=3)
    items = [_item(f"i{i}", inflammatory=0.9, district="Anand") for i in range(3)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 15)])
    signals = await detector.detect(story, items, published_at=times, now=T0)
    assert signals == []  # only 3 items, below signal_min_story_items=5


async def test_signals_fire_once_minimum_story_size_is_met() -> None:
    settings = Settings(
        signal_min_story_items=3, signal_window_minutes=60, signal_spike_min_count=2
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=10), item_count=3)
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 15)])
    signals = await detector.detect(story, items, published_at=times, now=T0)
    assert any(s.type == "spike" for s in signals)


# --- Phase E2: distinct-author requirement (spike/fast_spread) ---


async def test_spike_does_not_fire_with_a_single_distinct_author() -> None:
    settings = Settings(
        signal_window_minutes=60, signal_spike_min_count=2, signal_min_distinct_authors=2
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=10), item_count=3)
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 15)])
    author_keys = {item.item_id: "same_author_hash" for item in items}
    signals = await detector.detect(
        story, items, published_at=times, now=T0, author_keys=author_keys
    )
    assert not any(s.type == "spike" for s in signals)


async def test_spike_fires_with_enough_distinct_authors() -> None:
    settings = Settings(
        signal_window_minutes=60, signal_spike_min_count=2, signal_min_distinct_authors=2
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=10), item_count=3)
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 15)])
    author_keys = {item.item_id: f"author_{i}" for i, item in enumerate(items)}
    signals = await detector.detect(
        story, items, published_at=times, now=T0, author_keys=author_keys
    )
    assert any(s.type == "spike" for s in signals)


async def test_spike_distinct_author_gate_skipped_without_author_keys() -> None:
    """Omitting author_keys must not start raising or silently blocking
    everything — see docs/DECISIONS.md PE2-002."""
    settings = Settings(
        signal_window_minutes=60, signal_spike_min_count=2, signal_min_distinct_authors=2
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=10), item_count=3)
    items = [_item(f"i{i}") for i in range(3)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 15)])
    signals = await detector.detect(story, items, published_at=times, now=T0)  # no author_keys
    assert any(s.type == "spike" for s in signals)


async def test_fast_spread_does_not_fire_with_a_single_distinct_author() -> None:
    settings = Settings(
        spread_window_hours=6, spread_min_districts=3, signal_min_distinct_authors=2
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0)
    items = [_item(f"i{i}", district=d) for i, d in enumerate(["Anand", "Vadodara", "Bharuch"])]
    times = _times(items, [T0, T0 + timedelta(hours=1), T0 + timedelta(hours=3)])
    author_keys = {item.item_id: "same_author_hash" for item in items}
    signals = await detector.detect(
        story, items, published_at=times, now=T0 + timedelta(hours=4), author_keys=author_keys
    )
    assert not any(s.type == "fast_spread" for s in signals)


async def test_spam_burst_pattern_fires_nothing() -> None:
    """The exact shape the Phase E2 brief asks for: one author, many posts,
    one story, no district spread, no distinct-author diversity anywhere —
    must not fire a single signal."""
    settings = Settings(
        signal_window_minutes=60,
        signal_spike_min_count=3,
        signal_spike_ratio=2.0,
        signal_min_distinct_authors=2,
        signal_min_story_items=3,
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=2), item_count=15)
    items = [_item(f"spam{i}", inflammatory=0.8) for i in range(15)]
    times = _times(items, [T0 - timedelta(minutes=m) for m in range(0, 15 * 4, 4)])
    author_keys = {item.item_id: "repeat_poster_1" for item in items}
    signals = await detector.detect(
        story, items, published_at=times, now=T0, author_keys=author_keys
    )
    assert signals == []


async def test_all_signal_scores_are_within_0_1() -> None:
    settings = Settings(
        signal_window_minutes=60,
        signal_spike_min_count=2,
        spread_min_districts=2,
        provocative_min_items=2,
        provocative_score_floor=0.1,
        new_claim_min_items=2,
    )
    detector = WindowSignalDetector(settings)
    story = _story(first_seen=T0 - timedelta(hours=1), item_count=4)
    items = [
        _item("a", inflammatory=0.9, district="Anand"),
        _item("b", inflammatory=0.8, district="Vadodara"),
        _item("c", inflammatory=0.7, district="Bharuch"),
    ]
    times = _times(items, [T0 - timedelta(minutes=m) for m in (5, 10, 15)])
    signals = await detector.detect(story, items, published_at=times, now=T0)
    for signal in signals:
        assert 0.0 <= signal.score <= 1.0
