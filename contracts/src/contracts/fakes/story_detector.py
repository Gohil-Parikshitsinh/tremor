from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from contracts._util import cosine_similarity
from contracts.interfaces import StoryDetector
from contracts.models import EnrichedItem, Story

SIMILARITY_THRESHOLD = 0.5


class FakeStoryDetector:
    """Deterministic nearest-centroid clustering. Satisfies the `StoryDetector` protocol.

    Assigns an item to the most similar candidate story if its embedding is close
    enough to that story's centroid (cosine similarity), otherwise starts a new story.
    """

    def __init__(self, threshold: float = SIMILARITY_THRESHOLD) -> None:
        self.threshold = threshold

    async def assign(self, item: EnrichedItem, candidate_stories: list[Story]) -> Story:
        best: Story | None = None
        best_score = -1.0
        for candidate in candidate_stories:
            score = cosine_similarity(item.embedding, candidate.centroid)
            if score > best_score:
                best_score = score
                best = candidate

        now = datetime.now(UTC)
        if best is not None and best_score >= self.threshold:
            return best.model_copy(
                update={"last_seen": now, "item_count": best.item_count + 1}
            )

        district = item.places[0].district if item.places else None
        return Story(
            id=uuid4(),
            title=f"Emerging story ({item.item_id})",
            summary="Auto-clustered by FakeStoryDetector; no NLP summary in Phase 0.",
            centroid=item.embedding,
            area=item.location,
            district=district,
            first_seen=now,
            last_seen=now,
            item_count=1,
        )


_: StoryDetector = FakeStoryDetector()
