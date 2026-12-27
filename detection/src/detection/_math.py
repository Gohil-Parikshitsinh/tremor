"""Small numeric helpers shared by `detection.stories` and `detection.signals`.

Not part of `contracts._util` (that module is explicitly "not part of the
public contract" for `contracts/`'s own fakes) — `detection/` owns its own
copy so it never imports from `contracts` beyond `contracts.models`/
`contracts.interfaces`.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    va = np.asarray(a, dtype=np.float64)
    vb = np.asarray(b, dtype=np.float64)
    norm_a = float(np.linalg.norm(va)) or 1.0
    norm_b = float(np.linalg.norm(vb)) or 1.0
    return float(np.dot(va, vb) / (norm_a * norm_b))


def normalize(vec: Sequence[float]) -> list[float]:
    v = np.asarray(vec, dtype=np.float64)
    norm = float(np.linalg.norm(v))
    if norm == 0.0:
        return [float(x) for x in v]
    return [float(x) for x in (v / norm)]


def running_mean(prev: Sequence[float], prev_count: int, new: Sequence[float]) -> list[float]:
    """Unnormalized running mean of `prev` (over `prev_count` items) and one more `new`."""
    pv = np.asarray(prev, dtype=np.float64)
    nv = np.asarray(new, dtype=np.float64)
    total = prev_count + 1
    return [float(x) for x in ((pv * prev_count + nv) / total)]
