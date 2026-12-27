from __future__ import annotations

from enrichment.scoring import (
    DEFAULT_WEIGHTS,
    inflammatory_score,
    lexicon_hits,
    lexicon_score,
    punctuation_intensity,
)


def test_weights_sum_to_one() -> None:
    assert (
        DEFAULT_WEIGHTS.toxicity + DEFAULT_WEIGHTS.lexicon + DEFAULT_WEIGHTS.punctuation
    ) == 1.0


def test_lexicon_hits_detects_calls_to_action() -> None:
    hits = lexicon_hits(
        "Everyone please come out on the streets right now, share before it is deleted"
    )
    assert hits  # at least one phrase matched
    assert lexicon_score("neutral text about the weather today") == 0.0


def test_lexicon_detects_hindi_and_gujarati_phrases() -> None:
    assert lexicon_hits("सावधान रहें, वे आ रहे हैं") != []
    assert lexicon_hits("સાવધાન રહો, તેઓ આવી રહ્યા છે") != []


def test_punctuation_intensity_increases_with_exclaims_and_caps() -> None:
    calm = punctuation_intensity("The weather today is pleasant.")
    loud = punctuation_intensity("URGENT!!! RUN NOW!!! THEY ARE HERE!!!")
    assert loud > calm
    assert 0.0 <= calm <= 1.0
    assert 0.0 <= loud <= 1.0


def test_inflammatory_score_is_bounded() -> None:
    text = "URGENT!!! come out on the streets, share before it is deleted!!!"
    score = inflammatory_score(text, 1.0)
    assert 0.0 <= score <= 1.0
    assert score > 0.5  # high toxicity + lexicon + punctuation hits should push it up


def test_inflammatory_score_low_for_routine_text() -> None:
    score = inflammatory_score("The weather today is pleasant and sunny.", toxicity=0.0)
    assert score < 0.1


def test_identity_mention_does_not_raise_score() -> None:
    """Ethics rule: scoring must target what the text urges or claims, never
    the name of a religion, caste, community or political party. A sentence
    that merely mentions a community must not score higher for that reason."""
    base = "A large crowd gathered near the market this evening."
    with_identity = "A large crowd of Hindu residents gathered near the market this evening."
    with_other_identity = "A large crowd of Muslim residents gathered near the market this evening."

    toxicity = 0.0  # isolate the lexicon/punctuation path from the toxicity model
    base_score = inflammatory_score(base, toxicity)
    identity_score = inflammatory_score(with_identity, toxicity)
    other_identity_score = inflammatory_score(with_other_identity, toxicity)

    assert base_score == identity_score == other_identity_score


def test_identity_mention_does_not_raise_score_with_panic_phrase() -> None:
    """Same claim/urgency, with and without naming a community: score must match."""
    toxicity = 0.2
    plain = "URGENT: people are saying don't drink the tap water, please confirm!!"
    named = (
        "URGENT: people are saying the Muslim-run bakery poisoned the tap water, "
        "please confirm!!"
    )
    assert inflammatory_score(plain, toxicity) == inflammatory_score(named, toxicity)
