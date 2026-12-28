"""The real LangGraph verification graph: replaces Phase 0's two-node
skeleton. Implements `contracts.interfaces.Verifier` end to end.

Nodes, in order (see docs/AGENTS.md for the full writeup and a Mermaid
diagram):

1. **load_context** (no LLM) — selects up to `AGENT_MAX_ITEMS` of the
   story's most central items (nearest to the story centroid, if embeddings
   are given; otherwise the first `AGENT_MAX_ITEMS`), trims their text, and
   collects districts/signals/escalation score. Builds plain trimmed-text
   strings, never full `RawItem` objects, into the state every later node
   reads — `RawItem.author_handle_hash` therefore can never reach a prompt;
   `grep -n "author_handle_hash" agents/src/agents/*.py` finds it nowhere
   past this node's input.
2. **triage** (LLM) — classifies the story and extracts its main claim. Stops
   here (→ dropped) if `opinion`/`other` with no call to action.
3. **plan_queries** (LLM, then deterministic) — up to `AGENT_MAX_QUERIES`
   search queries; falls back to the claim itself if the LLM call fails.
4. **gather_evidence** (no LLM) — runs `EvidenceSearch` for each query,
   de-duplicates, keeps the top `AGENT_MAX_EVIDENCE`.
5. **fact_check** (LLM) — supports/contradicts/unclear + an exact quote per
   evidence item; a quote that isn't a literal substring of the stored
   snippet is forced to `unclear` (`_verify_quote_or_force_unclear`).
6. **score** (no LLM) — `agents.scoring.compute_risk_score`/`category_for`.
7. **decide** (no LLM) — `risk_score >= ALERT_MIN_RISK` → `"alert"`,
   otherwise `"dropped"`; attaches the final `AgentStep` and builds the
   `AlertCandidate` returned to the caller.

`run_verification` is the stable public entry point `worker.tasks.verify`
calls. Unlike Phase 0's skeleton (`Story` + a single search `query`, no
signals/escalation score), the real graph needs the story's items, signals
and escalation score to do anything meaningful — there is exactly one real
caller (the worker task), so this phase changed `run_verification`'s
signature outright rather than preserving a shape that couldn't carry what
the real graph needs; recorded as `docs/DECISIONS.md` PF-002.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from contracts.fakes import FakeEvidenceSearch
from contracts.interfaces import EvidenceSearch
from contracts.models import AgentStep, AlertCandidate, Evidence, RawItem, Signal, Story
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ValidationError

from agents._math import cosine_similarity
from agents.config import Settings, get_settings
from agents.llm import AgentLLMClient, ScriptedLLMClient
from agents.prompts import (
    FACT_CHECK_PROMPT_VERSION,
    PLAN_QUERIES_PROMPT_VERSION,
    TRIAGE_PROMPT_VERSION,
    build_fact_check_prompt,
    build_plan_queries_prompt,
    build_triage_prompt,
)
from agents.schemas import FactCheckResult, QueryPlan, TriageResult
from agents.scoring import category_for, compute_risk_score, severity_for

_ITEM_TEXT_TRIM_CHARS = 240


class VerificationState(TypedDict, total=False):
    # --- inputs (set before the graph runs) ---
    story: Story
    raw_items: list[RawItem]
    item_embeddings: dict[str, list[float]]
    signals: list[Signal]
    escalation_score: float
    districts: list[str]

    # --- load_context output ---
    context_texts: list[str]

    # --- triage output ---
    triage: dict[str, Any] | None
    stopped: bool
    stop_reason: str | None

    # --- plan_queries / gather_evidence / fact_check ---
    queries: list[str]
    evidence: list[Evidence]
    factcheck_component: float

    # --- score / decide ---
    risk_score: float
    severity: str
    category: str
    decision: str

    # --- trace ---
    reasoning: list[AgentStep]
    alert_candidate: AlertCandidate | None


def _step(agent: str, action: str, input_: dict[str, Any], output: dict[str, Any]) -> AgentStep:
    return AgentStep(
        agent=agent,
        action=action,
        input=input_,
        output=output,
        timestamp=datetime.now(UTC),
    )


async def _call_structured(
    llm_client: AgentLLMClient,
    *,
    system: str,
    prompt: str,
    schema: type[BaseModel],
    prompt_version: str,
) -> BaseModel:
    """Asks for JSON matching `schema`, validates it, retries once with the
    validation error appended to the prompt, then raises. No LLM node ever
    gets more than two attempts — see docs/AGENTS.md "Guardrails"."""
    last_error: Exception | None = None
    current_prompt = prompt
    for _attempt in range(2):
        raw = await llm_client.complete(
            current_prompt, system=system, temperature=0.0, prompt_version=prompt_version
        )
        try:
            return schema.model_validate_json(_extract_json(raw))
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            last_error = exc
            current_prompt = (
                f"{prompt}\n\nYour previous response was invalid JSON for the schema: {exc}. "
                "Respond again with ONLY corrected JSON matching the schema."
            )
    raise ValueError(f"{schema.__name__}: invalid JSON after retry: {last_error}")


def _extract_json(raw: str) -> str:
    """Strips a leading/trailing markdown code fence if the model added one
    despite being told not to; otherwise returns the text unchanged."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.endswith("```"):
            text = text[: -3]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def _select_central_items(
    items: list[RawItem],
    item_embeddings: dict[str, list[float]],
    centroid: list[float],
    max_items: int,
) -> list[RawItem]:
    if not item_embeddings:
        return items[:max_items]
    scored = sorted(
        items,
        key=lambda item: cosine_similarity(item_embeddings.get(str(item.id), []), centroid),
        reverse=True,
    )
    return scored[:max_items]


def _trim(text: str, limit: int = _ITEM_TEXT_TRIM_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def build_graph(
    llm_client: AgentLLMClient | None = None,
    evidence_search: EvidenceSearch | None = None,
    settings: Settings | None = None,
) -> CompiledStateGraph[VerificationState, None, VerificationState, VerificationState]:
    s = settings or get_settings()
    llm = llm_client or ScriptedLLMClient([Path(s.llm_script_path)])
    search = evidence_search or FakeEvidenceSearch()

    async def load_context(state: VerificationState) -> dict[str, Any]:
        story = state["story"]
        items = state.get("raw_items", [])
        embeddings = state.get("item_embeddings", {})
        selected = _select_central_items(items, embeddings, story.centroid, s.agent_max_items)
        context_texts = [_trim(item.text) for item in selected]
        districts = state.get("districts") or ([story.district] if story.district else [])
        step = _step(
            "load_context",
            "select_central_items",
            {"story_id": str(story.id), "total_items": len(items)},
            {
                "selected_items": len(context_texts),
                "districts": districts,
                "escalation_score": state.get("escalation_score", 0.0),
            },
        )
        return {
            "context_texts": context_texts,
            "districts": districts,
            "reasoning": [*state.get("reasoning", []), step],
        }

    async def triage(state: VerificationState) -> dict[str, Any]:
        story = state["story"]
        system, prompt = build_triage_prompt(story, state.get("context_texts", []))
        result = await _call_structured(
            llm,
            system=system,
            prompt=prompt,
            schema=TriageResult,
            prompt_version=TRIAGE_PROMPT_VERSION,
        )
        assert isinstance(result, TriageResult)
        stopped = result.classification in ("opinion", "other") and not result.has_call_to_action
        stop_reason = (
            f"classified as '{result.classification}' with no call to action: {result.reason}"
            if stopped
            else None
        )
        step = _step(
            "triage",
            "classify_and_extract_claim",
            {"story_id": str(story.id)},
            {**result.model_dump(), "stopped": stopped},
        )
        return {
            "triage": result.model_dump(),
            "stopped": stopped,
            "stop_reason": stop_reason,
            "reasoning": [*state.get("reasoning", []), step],
        }

    def route_after_triage(state: VerificationState) -> str:
        return "score" if state.get("stopped") else "plan_queries"

    async def plan_queries(state: VerificationState) -> dict[str, Any]:
        triage_result = state["triage"]
        assert triage_result is not None
        claim_en = triage_result["claim_en"]
        claim_original = triage_result["claim_original"]
        claim_language = triage_result["claim_language"]
        fallback = [claim_en]
        try:
            system, prompt = build_plan_queries_prompt(claim_en, claim_original, claim_language)
            result = await _call_structured(
                llm,
                system=system,
                prompt=prompt,
                schema=QueryPlan,
                prompt_version=PLAN_QUERIES_PROMPT_VERSION,
            )
            assert isinstance(result, QueryPlan)
            queries = result.queries[: s.agent_max_queries] or fallback
            used_fallback = False
        except Exception:  # noqa: BLE001 - deterministic fallback is the documented behaviour
            queries = fallback
            used_fallback = True
        step = _step(
            "plan_queries",
            "propose_search_queries",
            {"claim_en": claim_en},
            {"queries": queries, "used_fallback": used_fallback},
        )
        return {"queries": queries, "reasoning": [*state.get("reasoning", []), step]}

    async def gather_evidence(state: VerificationState) -> dict[str, Any]:
        queries = state.get("queries", [])
        seen: set[tuple[str, str]] = set()
        gathered: list[Evidence] = []
        for query in queries:
            for item in await search.search(query, max_results=s.agent_max_evidence):
                key = (item.url or "", item.snippet)
                if key in seen:
                    continue
                seen.add(key)
                gathered.append(item)
        gathered = gathered[: s.agent_max_evidence]
        step = _step(
            "gather_evidence",
            "search_reference_articles",
            {"queries": queries},
            {"evidence_count": len(gathered)},
        )
        return {"evidence": gathered, "reasoning": [*state.get("reasoning", []), step]}

    async def fact_check(state: VerificationState) -> dict[str, Any]:
        evidence = state.get("evidence", [])
        triage_result = state["triage"]
        assert triage_result is not None
        claim_en = triage_result["claim_en"]
        if not evidence:
            step = _step(
                "fact_check",
                "verify_claim_against_evidence",
                {"claim_en": claim_en, "evidence_count": 0},
                {"verdicts": []},
            )
            return {"evidence": [], "reasoning": [*state.get("reasoning", []), step]}

        system, prompt = build_fact_check_prompt(claim_en, [e.snippet for e in evidence])
        checked = list(evidence)
        forced_unclear = 0
        try:
            result = await _call_structured(
                llm,
                system=system,
                prompt=prompt,
                schema=FactCheckResult,
                prompt_version=FACT_CHECK_PROMPT_VERSION,
            )
            assert isinstance(result, FactCheckResult)
            for verdict in result.verdicts:
                if verdict.verdict == "unclear":
                    continue
                # Matched by content, not position: the quote must appear in
                # exactly one evidence item's own snippet (see
                # _match_evidence_by_quote) — this is what stops an invented
                # quote from ever driving the score, and sidesteps any
                # ambiguity in how the model numbers/orders evidence items.
                match_i = _match_evidence_by_quote(verdict.quote, checked)
                if match_i is None:
                    forced_unclear += 1
                    continue
                supports = verdict.verdict == "supports"
                checked[match_i] = checked[match_i].model_copy(update={"supports": supports})
        except Exception as exc:  # noqa: BLE001 - node fails cleanly: evidence stays unclear
            step = _step(
                "fact_check",
                "verify_claim_against_evidence",
                {"claim_en": claim_en, "evidence_count": len(evidence)},
                {"error": str(exc), "verdicts": []},
            )
            return {"evidence": evidence, "reasoning": [*state.get("reasoning", []), step]}

        step = _step(
            "fact_check",
            "verify_claim_against_evidence",
            {"claim_en": claim_en, "evidence_count": len(evidence)},
            {
                "supports": sum(1 for e in checked if e.supports is True),
                "contradicts": sum(1 for e in checked if e.supports is False),
                "unclear": sum(1 for e in checked if e.supports is None),
                "quotes_forced_unclear": forced_unclear,
            },
        )
        return {"evidence": checked, "reasoning": [*state.get("reasoning", []), step]}

    async def score(state: VerificationState) -> dict[str, Any]:
        triage_result = state.get("triage")
        signals = state.get("signals", [])
        escalation_score = state.get("escalation_score", 0.0)
        evidence = state.get("evidence", [])

        if state.get("stopped"):
            risk_score, fc = 0.0, 0.0
            category = (
                "tension"
                if triage_result and triage_result.get("has_call_to_action")
                else "rumour"
            )
        else:
            risk_score, fc = compute_risk_score(
                escalation_score=escalation_score, evidence=evidence, signals=signals
            )
            classification = triage_result["classification"] if triage_result else "other"
            has_cta = bool(triage_result and triage_result.get("has_call_to_action"))
            category = category_for(
                classification=classification,
                has_call_to_action=has_cta,
                factcheck_component_value=fc,
                signals=signals,
            )
        severity = severity_for(risk_score)
        step = _step(
            "score",
            "compute_risk_score",
            {
                "escalation_score": escalation_score,
                "signal_types": sorted({s.type for s in signals}),
                "factcheck_component": fc,
                "stopped": bool(state.get("stopped")),
            },
            {"risk_score": risk_score, "severity": severity, "category": category},
        )
        return {
            "risk_score": risk_score,
            "severity": severity,
            "category": category,
            "factcheck_component": fc,
            "reasoning": [*state.get("reasoning", []), step],
        }

    async def decide(state: VerificationState) -> dict[str, Any]:
        risk_score = state["risk_score"]
        decision = "alert" if risk_score >= s.alert_min_risk else "dropped"
        reason = (
            state.get("stop_reason")
            or f"risk_score {risk_score} below ALERT_MIN_RISK={s.alert_min_risk}"
            if decision == "dropped"
            else f"risk_score {risk_score} >= ALERT_MIN_RISK={s.alert_min_risk}"
        )
        step = _step(
            "decide",
            "decide_alert_or_drop",
            {"risk_score": risk_score, "alert_min_risk": s.alert_min_risk},
            {"decision": decision, "reason": reason},
        )
        reasoning = [*state.get("reasoning", []), step]
        candidate = AlertCandidate(
            story_id=state["story"].id,
            risk_score=risk_score,
            severity=state["severity"],  # type: ignore[arg-type]
            category=state["category"],  # type: ignore[arg-type]
            reasoning=reasoning,
            evidence=state.get("evidence", []),
        )
        return {"decision": decision, "reasoning": reasoning, "alert_candidate": candidate}

    graph: StateGraph[VerificationState, None, VerificationState, VerificationState] = (
        StateGraph(VerificationState)
    )
    graph.add_node("load_context", load_context)
    graph.add_node("triage", triage)
    graph.add_node("plan_queries", plan_queries)
    graph.add_node("gather_evidence", gather_evidence)
    graph.add_node("fact_check", fact_check)
    graph.add_node("score", score)
    graph.add_node("decide", decide)

    graph.set_entry_point("load_context")
    graph.add_edge("load_context", "triage")
    graph.add_conditional_edges(
        "triage", route_after_triage, {"score": "score", "plan_queries": "plan_queries"}
    )
    graph.add_edge("plan_queries", "gather_evidence")
    graph.add_edge("gather_evidence", "fact_check")
    graph.add_edge("fact_check", "score")
    graph.add_edge("score", "decide")
    graph.add_edge("decide", END)
    return graph.compile()


def _match_evidence_by_quote(quote: str, evidence: list[Evidence]) -> int | None:
    """Finds the one evidence item whose stored `snippet` literally contains
    `quote` as a substring. Requires a non-trivial quote (at least 12
    characters) so a short/empty quote can't accidentally "match" an
    unrelated item; returns `None` (verdict forced to unclear by the caller)
    if no item matches, or if more than one does (too ambiguous to trust)."""
    if len(quote.strip()) < 12:
        return None
    matches = [i for i, item in enumerate(evidence) if quote in item.snippet]
    return matches[0] if len(matches) == 1 else None


async def run_verification(
    story: Story,
    *,
    raw_items: list[RawItem],
    signals: list[Signal],
    escalation_score: float,
    item_embeddings: dict[str, list[float]] | None = None,
    districts: list[str] | None = None,
    llm_client: AgentLLMClient | None = None,
    evidence_search: EvidenceSearch | None = None,
    settings: Settings | None = None,
) -> AlertCandidate:
    """Runs the full verification graph for one story. The stable public
    entry point `worker.tasks.verify_story` calls. Implements
    `contracts.interfaces.Verifier.verify`'s contract (story (+ its items/
    signals/escalation score, which `Verifier.verify`'s bare
    `(story, evidence)` signature can't carry — see module docstring, PF-002)
    in, `AlertCandidate` out)."""
    graph = build_graph(llm_client, evidence_search, settings)
    result = await graph.ainvoke(
        VerificationState(
            story=story,
            raw_items=raw_items,
            item_embeddings=item_embeddings or {},
            signals=signals,
            escalation_score=escalation_score,
            districts=districts or [],
            reasoning=[],
        )
    )
    candidate: AlertCandidate | None = result.get("alert_candidate")
    assert candidate is not None  # always set by "decide" before END
    return candidate
