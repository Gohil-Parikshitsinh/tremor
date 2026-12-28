"""The hand-off-to-verification escalation formula.

A story's combined escalation score is a weighted sum of its current
signals' scores (one term per signal *type*, using that type's highest
current score if detected more than once), plus a small bonus per additional
*distinct* signal type beyond the first — multiple different kinds of signal
firing together on the same story is a stronger indicator than one strong
signal alone. Weights sum to 1.0 for a single signal type at score 1.0; the
co-occurrence bonus can push the total above that, so the result is clamped
to [0, 1].

`worker.tasks.detect_signals` sends `worker.tasks.verify_story(story_id)`
(disabled by default via `VERIFY_ON_SIGNAL`) the first time this score
crosses `VERIFY_THRESHOLD`, and again only once it has since risen by at
least `VERIFY_RESEND_DELTA` — see docs/DETECTION.md.
"""

from __future__ import annotations

from contracts.models import Signal

from detection.config import Settings, get_settings

_SIGNAL_WEIGHTS: dict[str, float] = {
    "spike": 0.30,
    "fast_spread": 0.25,
    "provocative_language": 0.25,
    "new_claim": 0.20,
}
_CO_OCCURRENCE_BONUS_PER_EXTRA_TYPE = 0.05


def compute_escalation_score(signals: list[Signal], settings: Settings | None = None) -> float:
    del settings  # reserved for future per-deployment weight overrides
    by_type: dict[str, float] = {}
    for signal in signals:
        by_type[signal.type] = max(by_type.get(signal.type, 0.0), signal.score)

    weighted = sum(
        _SIGNAL_WEIGHTS.get(sig_type, 0.0) * score for sig_type, score in by_type.items()
    )
    distinct_types = len(by_type)
    bonus = _CO_OCCURRENCE_BONUS_PER_EXTRA_TYPE * max(0, distinct_types - 1)
    return round(min(1.0, weighted + bonus), 4)


def should_send_verify(
    escalation_score: float,
    last_sent_score: float | None,
    settings: Settings | None = None,
) -> bool:
    """Whether `worker.tasks.verify_story` should (re-)send for this story now."""
    s = settings or get_settings()
    if escalation_score < s.verify_threshold:
        return False
    if last_sent_score is None:
        return True
    return escalation_score >= last_sent_score + s.verify_resend_delta
