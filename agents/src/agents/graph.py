"""LangGraph skeleton for story verification.

Phase 0 wires two nodes (gather evidence, then verify) using the `EvidenceSearch`
and `Verifier` fakes so the shape of the graph exists and can be exercised end to
end. There is no real multi-agent reasoning here: Phase B/agents replaces
`build_graph`'s default fakes with a real `EvidenceSearch` (a search API) and a
real `Verifier` (an LLM-backed LangGraph agent), without changing this module's
state shape or the two callers in `api`/`worker`.
"""

from __future__ import annotations

from typing import TypedDict

from contracts.fakes import FakeEvidenceSearch, FakeVerifier
from contracts.interfaces import EvidenceSearch, Verifier
from contracts.models import AlertCandidate, Evidence, Story
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph


class VerificationState(TypedDict):
    story: Story
    query: str
    evidence: list[Evidence]
    alert_candidate: AlertCandidate | None


def build_graph(
    evidence_search: EvidenceSearch | None = None,
    verifier: Verifier | None = None,
) -> CompiledStateGraph[VerificationState, None, VerificationState, VerificationState]:
    search = evidence_search or FakeEvidenceSearch()
    verify_with = verifier or FakeVerifier()

    async def gather_evidence(state: VerificationState) -> dict[str, object]:
        evidence = await search.search(state["query"])
        return {"evidence": evidence}

    async def verify(state: VerificationState) -> dict[str, object]:
        candidate = await verify_with.verify(state["story"], state["evidence"])
        return {"alert_candidate": candidate}

    graph: StateGraph[VerificationState, None, VerificationState, VerificationState] = (
        StateGraph(VerificationState)
    )
    graph.add_node("gather_evidence", gather_evidence)
    graph.add_node("verify", verify)
    graph.set_entry_point("gather_evidence")
    graph.add_edge("gather_evidence", "verify")
    graph.add_edge("verify", END)
    return graph.compile()


async def run_verification(
    story: Story,
    query: str,
    *,
    evidence_search: EvidenceSearch | None = None,
    verifier: Verifier | None = None,
) -> AlertCandidate:
    graph = build_graph(evidence_search, verifier)
    result = await graph.ainvoke(
        VerificationState(story=story, query=query, evidence=[], alert_candidate=None)
    )
    candidate: AlertCandidate | None = result["alert_candidate"]
    assert candidate is not None  # always set by the "verify" node before END
    return candidate
