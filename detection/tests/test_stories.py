from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from contracts._util import deterministic_embedding
from contracts.models import EnrichedItem, Place, RawItem, Story
from detection.config import Settings
from detection.stories import EmbeddingStoryDetector, merge_keeps_cohesion, recompute_title_summary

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


def _raw_item(text: str) -> RawItem:
    return RawItem(
        id=uuid4(),
        source_id=uuid4(),
        external_id="x",
        text=text,
        language="en",
        published_at=T0,
        collected_at=T0,
        content_hash=f"hash-{text}",
    )


# --- Phase E2: time decay ---


async def test_time_decay_requires_closer_match_for_a_long_quiet_story() -> None:
    text = "the exact same story text"
    quiet_since = T0
    now = T0 + timedelta(hours=24)  # exactly one half-life below
    settings = Settings(
        story_join_threshold=0.9, story_time_decay_half_life_hours=24.0, story_district_boost=0.0
    )
    detector = EmbeddingStoryDetector(settings)
    existing = _story(text, item_count=1, first_seen=quiet_since, last_seen=quiet_since)
    # Identical text -> raw cosine similarity 1.0, but after one half-life of
    # quiet the decayed score (~0.5) falls below the 0.9 floor.
    result = await detector.assign(_item(text), [existing], now=now)
    assert result.id != existing.id  # starts a new story instead of joining


async def test_time_decay_disabled_when_half_life_is_zero() -> None:
    text = "the exact same story text"
    settings = Settings(
        story_join_threshold=0.9, story_time_decay_half_life_hours=0, story_district_boost=0.0
    )
    detector = EmbeddingStoryDetector(settings)
    existing = _story(text, item_count=1, first_seen=T0, last_seen=T0)
    result = await detector.assign(_item(text), [existing], now=T0 + timedelta(hours=100))
    assert result.id == existing.id  # no decay -> still an exact match, still joins


# --- Phase E2: short-text join threshold ---


async def test_short_text_uses_its_own_lower_threshold() -> None:
    headline = "Ahmedabad flyover opens"  # well under story_short_text_max_chars
    other_headline = "New Ahmedabad flyover now open to traffic"
    raw_similarity = _cosine(
        deterministic_embedding(headline), deterministic_embedding(other_headline)
    )
    settings = Settings(
        story_join_threshold=raw_similarity + 0.05,  # would reject at the long-text floor
        story_join_threshold_short_text=raw_similarity - 0.05,  # not at the short-text floor
        story_short_text_max_chars=80,
        story_time_decay_half_life_hours=0,
        story_district_boost=0.0,
    )
    detector = EmbeddingStoryDetector(settings)
    existing = _story(headline, item_count=1)
    result = await detector.assign(
        _item(other_headline), [existing], now=T0, raw_item=_raw_item(other_headline)
    )
    assert result.id == existing.id


async def test_long_text_is_unaffected_by_the_short_text_threshold() -> None:
    long_text = "a very long paraphrase of an item " * 5
    other_text = "something unrelated but still long " * 5
    raw_similarity = _cosine(
        deterministic_embedding(long_text), deterministic_embedding(other_text)
    )
    settings = Settings(
        story_join_threshold=raw_similarity + 0.05,  # the (higher) long-text floor applies
        story_join_threshold_short_text=raw_similarity - 0.05,  # would join if mistakenly used
        story_short_text_max_chars=10,  # long_text is well over this
        story_time_decay_half_life_hours=0,
        story_district_boost=0.0,
    )
    detector = EmbeddingStoryDetector(settings)
    existing = _story(other_text, item_count=1)
    result = await detector.assign(
        _item(long_text), [existing], now=T0, raw_item=_raw_item(long_text)
    )
    assert result.id != existing.id  # the (high) long-text floor applies, not the short one


# --- Phase E2: anti-chaining ---


async def test_anti_chain_rejects_join_when_no_member_is_close_enough() -> None:
    """Even though the item clears the (lenient) join threshold against the
    drifted centroid, it must also be close to at least one actual member —
    otherwise the story is quietly drifting (over-chaining)."""
    drifted_centroid_text = "a blended, drifted topic"
    far_member_text = "a completely different first member of this story"
    item_text = "a third, loosely related item"
    settings = Settings(
        story_join_threshold=-1.0,  # would always join on centroid alone
        story_anti_chain_min_member_similarity=0.9,  # but members must be a near-exact match
        story_time_decay_half_life_hours=0,
        story_district_boost=0.0,
    )
    detector = EmbeddingStoryDetector(settings)
    existing = _story(drifted_centroid_text, item_count=1)
    candidate_members = {existing.id: [(far_member_text, deterministic_embedding(far_member_text))]}
    result = await detector.assign(
        _item(item_text), [existing], now=T0, candidate_members=candidate_members
    )
    assert result.id != existing.id


async def test_anti_chain_accepts_join_when_a_member_is_close_enough() -> None:
    text = "a repeated near-identical claim"
    settings = Settings(
        story_join_threshold=-1.0,
        story_anti_chain_min_member_similarity=0.99,
        story_time_decay_half_life_hours=0,
        story_district_boost=0.0,
    )
    detector = EmbeddingStoryDetector(settings)
    existing = _story("a drifted centroid, unrelated to the text above", item_count=1)
    candidate_members = {existing.id: [(text, deterministic_embedding(text))]}
    result = await detector.assign(
        _item(text), [existing], now=T0, candidate_members=candidate_members
    )
    assert result.id == existing.id  # identical to a member -> passes anti-chain


async def test_anti_chain_skipped_when_no_members_supplied() -> None:
    """Omitting candidate_members (older callers, brand-new stories) must not
    start raising or silently reject every join — see docs/DECISIONS.md
    PE2-003."""
    text = "seed text"
    settings = Settings(story_join_threshold=-1.0, story_anti_chain_min_member_similarity=0.99)
    detector = EmbeddingStoryDetector(settings)
    existing = _story("unrelated", item_count=1)
    result = await detector.assign(_item(text), [existing], now=T0)  # no candidate_members
    assert result.id == existing.id


# --- Phase E2: merge cohesion floor ---


def test_merge_keeps_cohesion_true_for_tightly_clustered_members() -> None:
    text = "the same claim, worded slightly differently each time"
    members_a = [deterministic_embedding(text) for _ in range(3)]
    members_b = [deterministic_embedding(text) for _ in range(3)]
    settings = Settings(story_merge_min_cohesion=0.9)
    assert merge_keeps_cohesion(members_a, members_b, settings) is True


def test_merge_keeps_cohesion_false_for_unrelated_members() -> None:
    members_a = [deterministic_embedding("completely unrelated topic one")]
    members_b = [deterministic_embedding("an entirely different unrelated topic two")]
    settings = Settings(story_merge_min_cohesion=0.9)
    assert merge_keeps_cohesion(members_a, members_b, settings) is False


def test_merge_keeps_cohesion_true_for_fewer_than_two_combined_members() -> None:
    settings = Settings(story_merge_min_cohesion=0.99)
    assert merge_keeps_cohesion([], [], settings) is True
    assert merge_keeps_cohesion([deterministic_embedding("x")], [], settings) is True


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
