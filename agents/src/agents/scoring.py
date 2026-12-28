"""The deterministic, documented risk-score formula.

No LLM output ever sets `risk_score` directly: every LLM node's output feeds
in only through specific, named fields (`TriageResult.classification`/
`has_call_to_action`, each `FactCheckVerdictItem.verdict` after its quote has
been checked against the stored snippet) — never a raw number the model
invented. See docs/AGENTS.md "Score formula" for the full writeup; this
module is the single source of truth the docs describe.

``risk_score = clamp01(
    0.40 * escalation_score
  + 0.35 * factcheck_component(evidence)
  + 0.15 * inflammatory_level(signals)
  + 0.10 * signal_type_component(signals)
)``

- **escalation_score** (0..1): the story's own escalation score
  (`detection.escalation.compute_escalation_score`, Phase E) — already a
  weighted signal summary; the single biggest input here on purpose: a story
  already judged escalating by Phase E's detectors is inherently higher-risk
  regardless of what the agents find.
- **factcheck_component**: `1.0` if any evidence item *contradicts* the
  claim (a claim actively denied by a fact-checker that's still spreading is
  the highest-risk misinformation case); `0.6` if no evidence contradicts or
  supports it (an unverified claim circulating with no corroboration —
  `docs/LABELLING_GUIDE.md`'s definition of `rumour`); `0.35` if evidence
  *supports* it (plausibly a real event worth informing the analyst about,
  not misinformation — still > 0, since a confirmed real event can still
  carry real tension/escalation risk).
- **inflammatory_level**: the highest current `provocative_language` signal
  score for the story, `0.0` if none fired.
- **signal_type_component**: how many of the 4 possible signal types
  (`spike`, `fast_spread`, `provocative_language`, `new_claim`) are present,
  as a fraction — co-occurring signal types are a stronger indicator than
  one alone (same idea `detection.escalation` already uses for its own
  co-occurrence bonus, reapplied here at the component level).

Severity bands (`severity_for`): `>= 0.7` high, `>= 0.4` medium, else low —
the same bands `contracts.fakes.FakeVerifier` already used, kept for
consistency across the codebase.

Category (`category_for`) follows `docs/LABELLING_GUIDE.md`'s definitions
exactly: `tension` when the content is a call to action or (the claim is
otherwise supported/real but accompanied by spread/provocation signals —
"the risk here is the conflict itself, not a disputed fact"); `rumour`
whenever the main claim is unverified or contradicted.
"""

from __future__ import annotations

from contracts.models import AlertCategory, Evidence, Severity, Signal

W_ESCALATION = 0.40
W_FACTCHECK = 0.35
W_INFLAMMATORY = 0.15
W_SIGNAL_TYPES = 0.10

# factcheck_component bands.
FACTCHECK_CONTRADICTED = 1.0
FACTCHECK_UNVERIFIED = 0.6
FACTCHECK_SUPPORTED = 0.35

_ALL_SIGNAL_TYPES = 4  # contracts.models.SignalType has 4 members
_CONFLICT_SIGNAL_TYPES = frozenset({"fast_spread", "provocative_language"})


def factcheck_component(evidence: list[Evidence]) -> float:
    if any(item.supports is False for item in evidence):
        return FACTCHECK_CONTRADICTED
    if any(item.supports is True for item in evidence):
        return FACTCHECK_SUPPORTED
    return FACTCHECK_UNVERIFIED


def inflammatory_level(signals: list[Signal]) -> float:
    scores = [s.score for s in signals if s.type == "provocative_language"]
    return max(scores) if scores else 0.0


def signal_type_component(signals: list[Signal]) -> float:
    distinct_types = {s.type for s in signals}
    return min(1.0, len(distinct_types) / _ALL_SIGNAL_TYPES)


def compute_risk_score(
    *, escalation_score: float, evidence: list[Evidence], signals: list[Signal]
) -> tuple[float, float]:
    """Returns `(risk_score, factcheck_component)` — the latter is also
    needed by `category_for`, computed once here rather than twice."""
    fc = factcheck_component(evidence)
    raw = (
        W_ESCALATION * escalation_score
        + W_FACTCHECK * fc
        + W_INFLAMMATORY * inflammatory_level(signals)
        + W_SIGNAL_TYPES * signal_type_component(signals)
    )
    return round(min(1.0, max(0.0, raw)), 4), fc


def severity_for(risk_score: float) -> Severity:
    if risk_score >= 0.7:
        return "high"
    if risk_score >= 0.4:
        return "medium"
    return "low"


def category_for(
    *,
    classification: str,
    has_call_to_action: bool,
    factcheck_component_value: float,
    signals: list[Signal],
) -> AlertCategory:
    del has_call_to_action  # independent triage flag; doesn't by itself imply tension
    # (e.g. a rumour urging people to share/avoid is still a rumour, not a
    # conflict between people/groups — docs/LABELLING_GUIDE.md).
    if classification == "call_to_action":
        return "tension"
    if factcheck_component_value >= FACTCHECK_UNVERIFIED:
        # Contradicted or unverified: the claim itself is what's in doubt.
        return "rumour"
    # Supported by evidence: plausibly a real event. Still `tension` if it
    # comes with spread/provocation signals (the risk is the conflict, not
    # the fact); otherwise there's no ongoing risk left for the analyst.
    if {s.type for s in signals} & _CONFLICT_SIGNAL_TYPES:
        return "tension"
    return "rumour"
