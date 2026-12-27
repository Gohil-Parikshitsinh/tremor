from __future__ import annotations

from uuid import uuid4

from contracts.interfaces import SignalDetector
from contracts.models import EnrichedItem, Signal, Story

SPIKE_ITEM_THRESHOLD = 3
FAST_SPREAD_ITEM_THRESHOLD = 5
PROVOCATIVE_SCORE_THRESHOLD = 0.5


class FakeSignalDetector:
    """Deterministic rule-based signal detection. Satisfies the `SignalDetector` protocol.

    Uses plain thresholds on item count and average inflammatory score over the
    story's current window (`story.first_seen` .. `story.last_seen`); no model calls.
    """

    async def detect(self, story: Story, items: list[EnrichedItem]) -> list[Signal]:
        signals: list[Signal] = []
        window = {"window_start": story.first_seen, "window_end": story.last_seen}

        if len(items) >= SPIKE_ITEM_THRESHOLD:
            signals.append(
                Signal(
                    id=uuid4(),
                    story_id=story.id,
                    type="spike",
                    score=min(1.0, len(items) / 10),
                    details={"item_count": len(items)},
                    **window,
                )
            )

        if len(items) >= FAST_SPREAD_ITEM_THRESHOLD:
            places = {place.name for item in items for place in item.places}
            signals.append(
                Signal(
                    id=uuid4(),
                    story_id=story.id,
                    type="fast_spread",
                    score=min(1.0, len(places) / 5),
                    details={"distinct_places": sorted(places)},
                    **window,
                )
            )

        if items:
            avg_inflammatory = sum(i.inflammatory_score for i in items) / len(items)
            if avg_inflammatory >= PROVOCATIVE_SCORE_THRESHOLD:
                signals.append(
                    Signal(
                        id=uuid4(),
                        story_id=story.id,
                        type="provocative_language",
                        score=avg_inflammatory,
                        details={"avg_inflammatory_score": avg_inflammatory},
                        **window,
                    )
                )

        if story.item_count == len(items):
            signals.append(
                Signal(
                    id=uuid4(),
                    story_id=story.id,
                    type="new_claim",
                    score=0.5,
                    details={"reason": "story has not been seen before this batch"},
                    **window,
                )
            )

        return signals


_: SignalDetector = FakeSignalDetector()
