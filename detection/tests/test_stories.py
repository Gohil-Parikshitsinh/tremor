from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from contracts._util import deterministic_embedding
from contracts.models import EnrichedItem, Place, Story
from detection.config import Settings
from detection.stories import EmbeddingStoryDetector, recompute_title_summary

T0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _item(
    text: str,
    *,
    places: list[Place] | None = None,
    location: tuple[float, float] | None = None,
    inflammatory: float = 0.0,
) -> EnrichedItem:
    return EnrichedItem(
        item_id=uuid4(),
        embedding=deterministic_embedding(text),
        places=places or [],
        location=location,
        inflammatory_score=inflammatory,
        toxicity_score=0.0,
    )


def _story(text: str, *, district: str | None = None, item_count: int = 1, **kw: object) -> Story:
    defaults = {
        "id": uuid4(),
        "title": "T",
        "summary": "S",
        "centroid": deterministic_embedding(text),
        "district": district,
        "first_seen": T0,
        "last_seen": T0,
        "item_count": item_count,
    }
    defaults.update(kw)
    return Story(**defaults)  # type: ignore[arg-type]


async def test_assign_requires_now_for_real_use() -> None:
    detector = EmbeddingStoryDetector()
    with pytest.raises(ValueError):
        await detector.assign(_item("x"), [])


async def test_new_story_when_no_candidates() -> None:
    detector = EmbeddingStoryDetector()
    item = _item("a brand new topic nobody has posted about")
    story = await detector.assign(item, [], now=T0)
    assert story.item_count == 1
    assert story.first_seen == T0
    assert story.last_seen == T0
    assert story.centroid == pytest.approx(item.embedding, abs=1e-9)  # already unit-norm


async def test_join_when_similarity_above_threshold() -> None:
    settings = Settings(story_join_threshold=0.5)
    detector = EmbeddingStoryDetector(settings)
    text = "contaminated water supply rumour spreading fast in Anand"
    existing = _story(text, item_count=1)
    same_topic_item = _item(text)
    later = T0.replace(hour=2)
    result = await detector.assign(same_topic_item, [existing], now=later)
    assert result.id == existing.id
    assert result.item_count == 2
    assert result.last_seen == later
    assert result.first_seen == T0  # unchanged: new item is later, not earlier


async def test_new_story_when_similarity_below_threshold() -> None:
    settings = Settings(story_join_threshold=0.9)
    detector = EmbeddingStoryDetector(settings)
    existing = _story("completely unrelated topic about sports scores")
    new_item = _item("a dispute over market stall placement escalated in Rajkot")
    result = await detector.assign(new_item, [existing], now=T0)
    assert result.id != existing.id
    assert result.item_count == 1


async def test_threshold_edge_join_at_exact_boundary() -> None:
    """At score == threshold exactly, the item joins (>=, not >)."""
    text = "edge case text for threshold boundary testing"
    embedding = deterministic_embedding(text)
    existing = _story(text)  # identical text -> cosine similarity == 1.0
    settings = Settings(story_join_threshold=1.0)
    detector = EmbeddingStoryDetector(settings)
    item = EnrichedItem(
        item_id=uuid4(), embedding=embedding, inflammatory_score=0.0, toxicity_score=0.0
    )
    result = await detector.assign(item, [existing], now=T0)
    assert result.id == existing.id


async def test_district_boost_tips_a_near_miss_into_joining() -> None:
    text_a = "vendor dispute escalates at the market"
    text_b = "market stall argument grows heated"
    raw_similarity = _cosine(deterministic_embedding(text_a), deterministic_embedding(text_b))

    # Pick a threshold just above the raw similarity and a boost just big
    # enough to cross it, whatever the hash-based fake embeddings' actual
    # (near-orthogonal) similarity happens to be.
    threshold = raw_similarity + 0.05
    boost = 0.10
    settings = Settings(story_join_threshold=threshold, story_district_boost=boost)
    detector = EmbeddingStoryDetector(settings)

    same_district = _story(text_a, district="Rajkot")
    other_district = _story(text_a, district="Anand")
    item = _item(text_b, places=[Place(name="Rajkot Market", kind="area", district="Rajkot")])

    result_same = await detector.assign(item, [same_district], now=T0)
    result_other = await detector.assign(item, [other_district], now=T0)

    assert raw_similarity < threshold  # without the boost, neither would join
    assert raw_similarity + boost >= threshold
    assert result_same.id == same_district.id  # boosted: joins
    assert result_other.id != other_district.id  # not boosted: starts new


async def test_district_boost_prefers_matching_district_candidate() -> None:
    """When two candidates are otherwise close, the matching-district one wins."""
    settings = Settings(story_join_threshold=0.0, story_district_boost=0.1)
    detector = EmbeddingStoryDetector(settings)
    text = "shared near-identical phrasing for both candidates"
    matching = _story(text, district="Rajkot")
    other = _story(text, district="Anand")
    item = _item(text, places=[Place(name="X", kind="area", district="Rajkot")])
    result = await detector.assign(item, [other, matching], now=T0)
    assert result.id == matching.id


async def test_centroid_update_is_normalized_running_mean() -> None:
    settings = Settings(story_join_threshold=-1.0)  # force join regardless of similarity
    detector = EmbeddingStoryDetector(settings)
    existing = _story("seed text", item_count=1)
    item = _item("a different follow-up text")
    result = await detector.assign(item, [existing], now=T0)

    import numpy as np

    expected_raw = (
        np.asarray(existing.centroid) * existing.item_count + np.asarray(item.embedding)
    ) / (existing.item_count + 1)
    expected = (expected_raw / np.linalg.norm(expected_raw)).tolist()
    assert result.centroid == pytest.approx(expected, abs=1e-9)
    # unit length
    assert np.linalg.norm(result.centroid) == pytest.approx(1.0, abs=1e-6)


async def test_centroid_update_weights_by_existing_item_count() -> None:
    settings = Settings(story_join_threshold=-1.0)
    detector = EmbeddingStoryDetector(settings)
    existing_small = _story("seed", item_count=1)
    existing_large = _story("seed", item_count=50)
    item = _item("new item text")

    result_small = await detector.assign(item, [existing_small], now=T0)
    result_large = await detector.assign(item, [existing_large], now=T0)

    # A story with many existing members should move its centroid less
    # towards a new item than a brand-new (count=1) story does.
    sim_small = _cosine(result_small.centroid, item.embedding)
    sim_large = _cosine(result_large.centroid, item.embedding)
    assert sim_small > sim_large


async def test_event_time_first_seen_last_seen_track_published_at_not_wallclock() -> None:
    """Replaying out-of-wall-clock-order events still keeps first/last_seen correct."""
    settings = Settings(story_join_threshold=-1.0)
    detector = EmbeddingStoryDetector(settings)
    existing = _story(
        "seed", item_count=1, first_seen=T0.replace(hour=5), last_seen=T0.replace(hour=5)
    )
    earlier_event = _item("earlier")
    result = await detector.assign(earlier_event, [existing], now=T0.replace(hour=1))
    assert result.first_seen == T0.replace(hour=1)
    assert result.last_seen == T0.replace(hour=5)


def _cosine(a: list[float], b: list[float]) -> float:
    import numpy as np

    va, vb = np.asarray(a), np.asarray(b)
    return float(np.dot(va, vb) / (np.linalg.norm(va) * np.linalg.norm(vb)))


# --- title/summary ---


def test_recompute_title_summary_picks_most_central_members_first_sentence() -> None:
    central_text = "The market dispute escalated quickly. Police were called in."
    off_center_text = "Completely unrelated chatter about cricket scores today."
    centroid = deterministic_embedding(central_text)
    members = [
        (off_center_text, deterministic_embedding(off_center_text)),
        (central_text, deterministic_embedding(central_text)),
    ]
    title, summary = recompute_title_summary(centroid, members)
    assert title == "The market dispute escalated quickly."
    assert "The market dispute escalated quickly." in summary


def test_recompute_title_summary_trims_long_title_to_120_chars() -> None:
    long_sentence = "A" + " very long sentence" * 20 + "."
    centroid = deterministic_embedding(long_sentence)
    members = [(long_sentence, centroid)]
    title, _summary = recompute_title_summary(centroid, members)
    assert len(title) <= 120


def test_recompute_title_summary_deduplicates_sentences_across_members() -> None:
    shared = "Everyone is talking about the same thing."
    text_a = f"{shared} More detail from poster A."
    text_b = f"{shared} More detail from poster B."
    centroid = deterministic_embedding(shared)
    members = [
        (text_a, deterministic_embedding(text_a)),
        (text_b, deterministic_embedding(text_b)),
    ]
    settings = Settings(story_summary_max_sentences=3)
    _title, summary = recompute_title_summary(centroid, members, settings)
    assert summary.count(shared) == 1


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("en", "Water contamination rumour spreads in Anand. Officials deny the claim."),
        ("hi", "आणंद में पानी दूषित होने की अफवाह फैली। अधिकारियों ने दावे को खारिज किया।"),
        ("gu", "આણંદમાં પાણી દૂષિત થયાની અફવા ફેલાઈ. અધિકારીઓએ દાવાને નકારી કાઢ્યો."),
    ],
)
def test_recompute_title_summary_preserves_original_language_and_script(
    language: str, text: str
) -> None:
    centroid = deterministic_embedding(text)
    members = [(text, centroid)]
    title, summary = recompute_title_summary(centroid, members)
    # No translation/transliteration: the title/summary are verbatim substrings
    # of the original text, in its original script.
    assert title in text
    assert title != ""
    assert summary != ""
