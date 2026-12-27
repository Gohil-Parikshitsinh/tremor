from __future__ import annotations

import os

import pytest
from enrichment.toxicity import FakeToxicityClassifier, RealToxicityClassifier


def test_fake_toxicity_classifier_is_deterministic_and_bounded() -> None:
    clf = FakeToxicityClassifier()
    calm = clf.score("The weather today is pleasant.")
    toxic = clf.score("You disgusting traitor, shut up.")
    assert 0.0 <= calm <= 1.0
    assert 0.0 <= toxic <= 1.0
    assert toxic > calm


def test_fake_toxicity_classifier_batch_matches_single() -> None:
    clf = FakeToxicityClassifier()
    texts = ["hello", "you idiot"]
    assert clf.score_batch(texts) == [clf.score(t) for t in texts]


# The real model is ~1GB and must never be downloaded during routine
# `make test`/CI runs.
_RUN_REAL = os.environ.get("TREMOR_RUN_REAL_MODEL_TESTS") == "1"


@pytest.mark.skipif(
    not _RUN_REAL, reason="set TREMOR_RUN_REAL_MODEL_TESTS=1 to exercise the real toxicity model"
)
def test_real_toxicity_classifier_scores_are_bounded() -> None:
    clf = RealToxicityClassifier()
    scores = clf.score_batch(
        [
            "The weather today is pleasant and sunny.",
            "You disgusting traitor, shut up, nobody wants you here.",
        ]
    )
    assert all(0.0 <= s <= 1.0 for s in scores)
