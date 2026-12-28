from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agents.scoring import (
    category_for,
    compute_risk_score,
    factcheck_component,
    severity_for,
    signal_type_component,
)
from contracts.models import Evidence, Signal


def _signal(type_: str, score: float) -> Signal:
    return Signal(
        id=uuid4(),
        story_id=uuid4(),
        type=type_,  # type: ignore[arg-type]
        score=score,
        window_start=datetime(2026, 1, 1, tzinfo=UTC),
        window_end=datetime(2026, 1, 1, 1, tzinfo=UTC),
        details={},
    )


def _evidence(supports: bool | None) -> Evidence:
    return Evidence(
        source="Test Source",
        url=None,
        snippet="some snippet text",
        supports=supports,
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_factcheck_component_bands() -> None:
    assert factcheck_component([_evidence(False), _evidence(True)]) == 1.0  # contradicted wins
    assert factcheck_component([_evidence(True)]) == 0.35
    assert factcheck_component([_evidence(None)]) == 0.6
    assert factcheck_component([]) == 0.6


def test_signal_type_component_fraction_of_four() -> None:
    assert signal_type_component([]) == 0.0
    assert signal_type_component([_signal("spike", 0.5)]) == 0.25
    assert (
        signal_type_component([_signal("spike", 0.5), _signal("fast_spread", 0.5)]) == 0.5
    )


def test_severity_bands() -> None:
    assert severity_for(0.0) == "low"
    assert severity_for(0.39) == "low"
    assert severity_for(0.4) == "medium"
    assert severity_for(0.69) == "medium"
    assert severity_for(0.7) == "high"
    assert severity_for(1.0) == "high"


def test_compute_risk_score_is_deterministic_and_bounded() -> None:
    signals = [_signal("spike", 1.0), _signal("provocative_language", 0.8)]
    evidence = [_evidence(False)]
    score1, fc1 = compute_risk_score(escalation_score=0.9, evidence=evidence, signals=signals)
    score2, fc2 = compute_risk_score(escalation_score=0.9, evidence=evidence, signals=signals)
    assert score1 == score2
    assert fc1 == fc2 == 1.0
    assert 0.0 <= score1 <= 1.0
    # 0.40*0.9 + 0.35*1.0 + 0.15*0.8 + 0.10*0.5
    assert score1 == round(0.40 * 0.9 + 0.35 * 1.0 + 0.15 * 0.8 + 0.10 * 0.5, 4)


def test_compute_risk_score_clamped_to_one() -> None:
    signals = [
        _signal("spike", 1.0),
        _signal("fast_spread", 1.0),
        _signal("provocative_language", 1.0),
        _signal("new_claim", 1.0),
    ]
    score, _ = compute_risk_score(
        escalation_score=1.0, evidence=[_evidence(False)], signals=signals
    )
    assert score == 1.0


def test_category_rumour_when_unverified_or_contradicted() -> None:
    assert (
        category_for(
            classification="factual_claim",
            has_call_to_action=True,
            factcheck_component_value=1.0,
            signals=[],
        )
        == "rumour"
    )
    assert (
        category_for(
            classification="factual_claim",
            has_call_to_action=False,
            factcheck_component_value=0.6,
            signals=[],
        )
        == "rumour"
    )


def test_category_tension_for_call_to_action_classification() -> None:
    assert (
        category_for(
            classification="call_to_action",
            has_call_to_action=True,
            factcheck_component_value=0.35,
            signals=[],
        )
        == "tension"
    )


def test_category_tension_for_supported_claim_with_conflict_signals() -> None:
    assert (
        category_for(
            classification="event_report",
            has_call_to_action=False,
            factcheck_component_value=0.35,
            signals=[_signal("provocative_language", 0.7)],
        )
        == "tension"
    )


def test_category_rumour_for_supported_claim_with_no_conflict_signals() -> None:
    assert (
        category_for(
            classification="event_report",
            has_call_to_action=False,
            factcheck_component_value=0.35,
            signals=[],
        )
        == "rumour"
    )
