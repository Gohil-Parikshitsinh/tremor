from __future__ import annotations

from contracts._util import deterministic_embedding
from contracts.interfaces import Embedder
from contracts.models import EMBEDDING_DIM


class FakeEmbedder:
    """Deterministic stand-in for Phase B's real embedding model.

    Satisfies the `Embedder` protocol. Same text always maps to the same vector,
    so cosine similarity between related synthetic items stays stable in tests.
    """

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    async def embed(self, text: str) -> list[float]:
        return deterministic_embedding(text, self.dim)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [deterministic_embedding(text, self.dim) for text in texts]


_: Embedder = FakeEmbedder()
