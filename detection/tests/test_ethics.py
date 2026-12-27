"""Ethics guardrail: no detection rule may read which community, religion,
caste or party is mentioned.

`WindowSignalDetector`/`EmbeddingStoryDetector` only ever consume embeddings
(cosine similarity), places/districts, timestamps and the numeric
`inflammatory_score`/`toxicity_score` fields — never `EnrichedItem.entities`
or raw text. This test constructs two otherwise-identical synthetic stories
that differ only in which community is named in their `entities`, with
identical embeddings/scores/places/times, and asserts they produce exactly
the same signals (type, score and every detail).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from contracts._util import deterministic_embedding
from contracts.models import EnrichedItem, Entity, Place, Story
from detection.config import Settings
from detection.signals import WindowSignalDetector

T0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _build_scenario(
    community: str,
) -> tuple[Story, list[EnrichedItem], dict[UUID, datetime]]:
    story = Story(
        id=uuid4(),
        title="T",
        summary="S",
        centroid=deterministic_embedding("shared-centroid"),
        first_seen=T0 - timedelta(hours=1),
        last_seen=T0 - timedelta(hours=1),
        item_count=3,
    )
    items = [
        EnrichedItem(
            item_id=uuid4(),
            embedding=deterministic_embedding("shared-centroid"),
            places=[Place(name="Anand", kind="district", district="Anand")],
            inflammatory_score=0.9,
            toxicity_score=0.5,
            # The only thing that differs between the two scenarios: which
            # community is named in a detected entity. Nothing in
            # WindowSignalDetector reads `entities`.
            entities=[Entity(text=community, type="community", start=0, end=len(community))],
        )
        for _ in range(3)
    ]
    times = {
        item.item_id: T0 - timedelta(minutes=m)
        for item, m in zip(items, (5, 15, 25), strict=True)
    }
    return story, items, times


async def test_signals_identical_when_only_named_community_differs() -> None:
    settings = Settings(
        signal_window_minutes=60,
        signal_spike_min_count=2,
        spread_min_districts=2,
        provocative_min_items=2,
        provocative_score_floor=0.1,
        new_claim_min_items=2,
        new_claim_hours=6,
    )
    detector = WindowSignalDetector(settings)

    story_a, items_a, times_a = _build_scenario("Community A")
    story_b, items_b, times_b = _build_scenario("Community B")

    signals_a = await detector.detect(story_a, items_a, published_at=times_a, now=T0)
    signals_b = await detector.detect(story_b, items_b, published_at=times_b, now=T0)

    assert len(signals_a) > 0  # the test is meaningful only if something actually fires
    assert [(s.type, s.score) for s in signals_a] == [(s.type, s.score) for s in signals_b]
    assert [s.details for s in signals_a] == [s.details for s in signals_b]
