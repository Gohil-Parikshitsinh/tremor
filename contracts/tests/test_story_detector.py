from datetime import UTC, datetime
from uuid import uuid4

from contracts._util import deterministic_embedding
from contracts.fakes import FakeStoryDetector
from contracts.models import EnrichedItem, Story


def _enriched(text: str) -> EnrichedItem:
    return EnrichedItem(
        item_id=uuid4(),
        embedding=deterministic_embedding(text),
        inflammatory_score=0.0,
        toxicity_score=0.0,
    )


async def test_assign_creates_new_story_when_no_candidates() -> None:
    detector = FakeStoryDetector()
    item = _enriched("a brand new topic")
    story = await detector.assign(item, candidate_stories=[])
    assert isinstance(story, Story)
    assert story.item_count == 1
    assert story.centroid == item.embedding


async def test_assign_joins_similar_existing_story() -> None:
    detector = FakeStoryDetector()
    text = "contaminated water supply rumour spreading"
    seed_item = _enriched(text)
    existing = Story(
        id=uuid4(),
        title="Water rumour",
        summary="...",
        centroid=seed_item.embedding,
        first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        last_seen=datetime(2026, 1, 1, tzinfo=UTC),
        item_count=1,
    )
    same_story_item = _enriched(text)
    result = await detector.assign(same_story_item, candidate_stories=[existing])
    assert result.id == existing.id
    assert result.item_count == 2


async def test_assign_starts_new_story_when_dissimilar() -> None:
    detector = FakeStoryDetector()
    existing = Story(
        id=uuid4(),
        title="Unrelated",
        summary="...",
        centroid=deterministic_embedding("completely unrelated topic about sports"),
        first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        last_seen=datetime(2026, 1, 1, tzinfo=UTC),
        item_count=1,
    )
    new_item = _enriched("a dispute over market stall placement escalated")
    result = await detector.assign(new_item, candidate_stories=[existing])
    assert result.id != existing.id
