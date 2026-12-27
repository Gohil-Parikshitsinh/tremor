from __future__ import annotations

import math

from agreement import (
    LabelPair,
    _pick_best_pair,
    cohens_kappa,
    compute_agreement,
    raw_agreement,
)


def test_cohens_kappa_hand_checked_example() -> None:
    # Hand-checked by hand (see eval/labelling tests): A/B label 4 items.
    #   item  A        B
    #   1     rumour   rumour    (agree)
    #   2     tension  normal    (disagree)
    #   3     normal   normal    (agree)
    #   4     rumour   tension   (disagree)
    # po = 2/4 = 0.5
    # A marginals: rumour=2, tension=1, normal=1 -> 0.5, 0.25, 0.25
    # B marginals: rumour=1, tension=1, normal=2 -> 0.25, 0.25, 0.5
    # pe = 0.5*0.25 + 0.25*0.25 + 0.25*0.5 = 0.125 + 0.0625 + 0.125 = 0.3125
    # kappa = (0.5 - 0.3125) / (1 - 0.3125) = 0.1875 / 0.6875 = 0.272727...
    pairs = [
        ("rumour", "rumour"),
        ("tension", "normal"),
        ("normal", "normal"),
        ("rumour", "tension"),
    ]
    assert raw_agreement(pairs) == 0.5
    assert math.isclose(cohens_kappa(pairs), 0.1875 / 0.6875, rel_tol=1e-9)
    assert math.isclose(cohens_kappa(pairs), 0.272727272727, rel_tol=1e-6)


def test_cohens_kappa_perfect_agreement() -> None:
    pairs = [("rumour", "rumour"), ("normal", "normal"), ("tension", "tension")]
    assert raw_agreement(pairs) == 1.0
    assert cohens_kappa(pairs) == 1.0


def test_cohens_kappa_empty_is_nan() -> None:
    assert math.isnan(raw_agreement([]))
    assert math.isnan(cohens_kappa([]))


def test_cohens_kappa_chance_level_agreement_is_near_zero() -> None:
    # Both raters independently split 50/50 between two labels in a pattern
    # that matches exactly what their marginals would predict by chance.
    pairs = [
        ("rumour", "rumour"),
        ("rumour", "normal"),
        ("normal", "rumour"),
        ("normal", "normal"),
    ]
    assert math.isclose(cohens_kappa(pairs), 0.0, abs_tol=1e-9)


def test_compute_agreement_overall_and_per_language() -> None:
    pairs = [
        LabelPair(item_id="1", language="en", label_a="rumour", label_b="rumour"),
        LabelPair(item_id="2", language="en", label_a="normal", label_b="tension"),
        LabelPair(item_id="3", language="hi", label_a="normal", label_b="normal"),
    ]
    report = compute_agreement(pairs)
    assert report.overall.n == 3
    assert report.by_language["en"].n == 2
    assert report.by_language["hi"].n == 1
    assert len(report.disagreements) == 1
    assert report.disagreements[0].item_id == "2"


def test_pick_best_pair_chooses_largest_overlap() -> None:
    by_item = {
        "1": {"alice": "rumour", "bob": "rumour"},
        "2": {"alice": "rumour", "bob": "tension"},
        "3": {"alice": "normal", "carol": "normal"},
    }
    assert _pick_best_pair(by_item) == ("alice", "bob")
