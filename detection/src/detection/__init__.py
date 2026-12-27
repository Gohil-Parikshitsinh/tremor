"""Phase E: real `StoryDetector`/`SignalDetector` for Tremor.

`detection.stories.EmbeddingStoryDetector` and `detection.signals.WindowSignalDetector`
implement `contracts.interfaces.StoryDetector`/`SignalDetector`. The Celery tasks that
run them (`worker.tasks.assign_story`, `worker.tasks.detect_signals`, etc.) live in
`worker/src/worker/tasks/stories.py`, not here, so this package stays a plain library
with no Celery/DB dependency of its own — see docs/DETECTION.md.
"""

from __future__ import annotations

from detection.escalation import compute_escalation_score, should_send_verify
from detection.signals import WindowSignalDetector
from detection.stories import EmbeddingStoryDetector, recompute_title_summary

__all__ = [
    "EmbeddingStoryDetector",
    "WindowSignalDetector",
    "compute_escalation_score",
    "recompute_title_summary",
    "should_send_verify",
]
