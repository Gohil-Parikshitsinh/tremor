from datetime import UTC, datetime
from uuid import uuid4

from contracts.fakes import FakeVerifier
from contracts.models import AlertCandidate, Evidence, Story


def _story(item_count: int) -> Story:
    return Story(
        id=uuid4(),
        title="t",
        summary="s",
        centroid=[0.0] * 1024,
        first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        last_seen=datetime(2026, 1, 1, tzinfo=UTC),
        item_count=item_count,
    )


def _evidence(supports: bool | None) -> Evidence:
    return Evidence(
        source="s",
        snippet="snippet",
        supports=supports,
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


async def test_verify_flags_rumour_when_evidence_contradicts() -> None:
    verifier = FakeVerifier()
    candidate = await verifier.verify(_story(10), evidence=[_evidence(False), _evidence(False)])
    assert isinstance(candidate, AlertCandidate)
    assert candidate.category == "rumour"
    assert 0.0 <= candidate.risk_score <= 1.0
    assert candidate.reasoning


async def test_verify_flags_tension_when_evidence_supports() -> None:
    verifier = FakeVerifier()
    candidate = await verifier.verify(_story(10), evidence=[_evidence(True), _evidence(True)])
    assert candidate.category == "tension"
