from __future__ import annotations

from uuid import UUID, uuid4

from sample import DEFAULT_KEYWORDS, ItemRecord, build_sample


def _item(
    *,
    source_type: str = "rss",
    language: str = "en",
    text: str = "routine update",
    score: float | None = None,
) -> ItemRecord:
    return ItemRecord(
        id=uuid4(), source_type=source_type, language=language, text=text, inflammatory_score=score
    )


def test_build_sample_is_deterministic_for_same_seed() -> None:
    items = [_item() for _ in range(50)]
    result_a = build_sample(items, size=20, seed=42)
    result_b = build_sample(items, size=20, seed=42)
    assert [r.item_id for r in result_a.rows] == [r.item_id for r in result_b.rows]
    assert [r.stratum for r in result_a.rows] == [r.stratum for r in result_b.rows]


def test_build_sample_different_seed_can_differ() -> None:
    items = [_item() for _ in range(50)]
    result_a = build_sample(items, size=20, seed=1)
    result_b = build_sample(items, size=20, seed=2)
    assert [r.item_id for r in result_a.rows] != [r.item_id for r in result_b.rows]


def test_build_sample_respects_strata_split() -> None:
    items = [_item() for _ in range(100)]
    result = build_sample(items, size=50, seed=7, random_frac=0.6)
    assert result.flagged_count == 20  # round(50 * 0.4)
    assert result.random_count == 30
    assert len(result.rows) == 50
    strata = {row.stratum for row in result.rows}
    assert strata <= {"flagged", "random"}


def test_build_sample_no_duplicate_items_across_strata() -> None:
    items = [_item() for _ in range(80)]
    result = build_sample(items, size=40, seed=3)
    ids = [row.item_id for row in result.rows]
    assert len(ids) == len(set(ids))


def test_build_sample_uses_enrichment_scores_when_present() -> None:
    high = _item(text="routine chatter", score=0.95)
    low = [_item(text="routine chatter", score=0.01) for _ in range(10)]
    items = [high, *low]
    result = build_sample(items, size=3, seed=5, random_frac=0.0)
    assert result.used_enrichment_scores is True
    flagged_ids = {row.item_id for row in result.rows if row.stratum == "flagged"}
    assert high.id in flagged_ids


def test_build_sample_falls_back_to_keywords_when_no_enrichments() -> None:
    keyword_text = f"BREAKING: {DEFAULT_KEYWORDS[0]} water supply, {DEFAULT_KEYWORDS[4]}!"
    inflammatory = _item(text=keyword_text)
    routine = [_item(text="local cricket tournament starts this weekend") for _ in range(10)]
    items = [inflammatory, *routine]
    result = build_sample(items, size=3, seed=5, random_frac=0.0)
    assert result.used_enrichment_scores is False
    flagged_ids = {row.item_id for row in result.rows if row.stratum == "flagged"}
    assert inflammatory.id in flagged_ids


def test_build_sample_min_per_cell_covers_small_cells() -> None:
    # One lone telegram/gu item among a sea of rss/en items: with min_per_cell=1
    # it must still show up in the random stratum rather than being drowned out.
    lone = _item(source_type="telegram", language="gu")
    majority = [_item(source_type="rss", language="en") for _ in range(100)]
    items = [lone, *majority]
    result = build_sample(items, size=10, seed=11, random_frac=1.0, min_per_cell=1)
    chosen_ids = {row.item_id for row in result.rows}
    assert lone.id in chosen_ids


def test_build_sample_handles_fewer_items_than_requested_size() -> None:
    items = [_item() for _ in range(5)]
    result = build_sample(items, size=400, seed=1)
    assert len(result.rows) == 5


def test_build_sample_rejects_invalid_size() -> None:
    import pytest

    with pytest.raises(ValueError):
        build_sample([_item()], size=0, seed=1)


def test_item_record_id_is_uuid() -> None:
    item = _item()
    assert isinstance(item.id, UUID)
