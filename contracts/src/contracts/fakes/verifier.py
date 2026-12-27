from __future__ import annotations

from datetime import UTC, datetime

from contracts.interfaces import Verifier
from contracts.models import AgentStep, AlertCandidate, AlertCategory, Evidence, Severity, Story


def _severity_for(risk_score: float) -> Severity:
    if risk_score >= 0.7:
        return "high"
    if risk_score >= 0.4:
        return "medium"
    return "low"


class FakeVerifier:
    """Deterministic heuristic standing in for the real LangGraph verification agent.

    Satisfies the `Verifier` protocol. Combines story size with how much of the
    gathered evidence contradicts the claim, with no LLM call involved.
    """

    async def verify(self, story: Story, evidence: list[Evidence]) -> AlertCandidate:
        contradicting = sum(1 for item in evidence if item.supports is False)
        supporting = sum(1 for item in evidence if item.supports is True)

        risk_score = min(1.0, (story.item_count / 20) + 0.15 * contradicting)
        category: AlertCategory = "rumour" if contradicting > supporting else "tension"

        step = AgentStep(
            agent="fake-verifier",
            action="heuristic_score",
            input={
                "story_id": str(story.id),
                "item_count": story.item_count,
                "evidence_count": len(evidence),
            },
            output={
                "risk_score": risk_score,
                "contradicting": contradicting,
                "supporting": supporting,
            },
            timestamp=datetime.now(UTC),
        )

        return AlertCandidate(
            story_id=story.id,
            risk_score=risk_score,
            severity=_severity_for(risk_score),
            category=category,
            reasoning=[step],
            evidence=evidence,
        )


_: Verifier = FakeVerifier()
