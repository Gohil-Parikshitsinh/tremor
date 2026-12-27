"""Internal helpers shared by the fakes. Not part of the public contract."""

from __future__ import annotations

import hashlib
import math

from contracts.models import EMBEDDING_DIM


def deterministic_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """A stable, L2-normalized pseudo-embedding derived from `text`'s hash.

    No model download, no network, no randomness: the same text always yields the
    same vector, which is all the fakes need to exercise cosine-similarity clustering.
    """
    values: list[float] = []
    counter = 0
    seed = text.encode("utf-8")
    while len(values) < dim:
        digest = hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
        for i in range(0, len(digest) - 1, 2):
            if len(values) >= dim:
                break
            raw = int.from_bytes(digest[i : i + 2], "big")
            values.append(raw / 65535 * 2 - 1)
        counter += 1
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
    norm_b = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (norm_a * norm_b)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def handle_hash(handle: str) -> str:
    """Salted-looking hash standing in for the real pipeline's handle hashing."""
    return hashlib.sha256(f"tremor-fake-salt::{handle}".encode()).hexdigest()
