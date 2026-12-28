"""Tiny, self-contained vector math `agents.graph`'s `load_context` node needs.

Deliberately duplicated from `detection._math` (one function) rather than
imported: `detection/` is Phase E2's owned area, developed in parallel in a
separate worktree, and importing across that boundary would create exactly
the kind of merge-order coupling the two phases are meant to avoid — the same
reasoning `worker.tasks.stories._load_raw_item`'s docstring gives for its own
deliberate duplication.
"""

from __future__ import annotations

import math


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
