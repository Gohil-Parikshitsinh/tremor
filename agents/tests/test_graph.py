from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agents.graph import run_verification
from contracts.models import AlertCandidate, Story


async def test_run_verification_produces_alert_candidate() -> None:
    story = Story(
        id=uuid4(),
        title="Test story",
        summary="A story used only by agents/tests.",
        centroid=[0.0] * 1024,
        first_seen=datetime(2026, 1, 1, tzinfo=UTC),
        last_seen=datetime(2026, 1, 1, tzinfo=UTC),
        item_count=5,
    )
    candidate = await run_verification(story, query="water contamination rumour")
    assert isinstance(candidate, AlertCandidate)
    assert candidate.story_id == story.id
    assert candidate.evidence
