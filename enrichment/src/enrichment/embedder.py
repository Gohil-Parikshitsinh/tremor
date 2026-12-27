"""Real multilingual Embedder: implements `contracts.interfaces.Embedder`.

Model: `BAAI/bge-m3` via `sentence-transformers`, CPU. Trained for dense
retrieval across 100+ languages including Hindi, Gujarati and code-mixed
(Hinglish) text (see docs/ENRICHMENT.md), and its dense output is exactly
`contracts.models.EMBEDDING_DIM` (1024) dimensions — no projection needed.
Embeddings are L2-normalised (`normalize_embeddings=True`) so cosine
similarity is a plain dot product downstream (story clustering, Phase E).

Loaded lazily (first call), once per process, and reused for every
subsequent `embed`/`embed_batch` call; `embed_batch` is the fast path (one
forward pass for the whole list) — `enrich_backfill` should prefer it.

`enrichment.config.Settings.embedder` ("fake" | "bge-m3") selects between
this and `contracts.fakes.FakeEmbedder`; tests and CI always use the fake.
"""

from __future__ import annotations

import asyncio

from contracts.models import EMBEDDING_DIM

from enrichment.config import get_settings


class RealEmbedder:
    def __init__(self, model_name: str | None = None, batch_size: int | None = None) -> None:
        settings = get_settings()
        self._model_name = model_name or settings.embedder_model_name
        self._batch_size = batch_size or settings.embedder_batch_size
        self._model: object | None = None

    def _ensure_loaded(self) -> object:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name, device="cpu")
        return self._model

    async def embed(self, text: str) -> list[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._embed_batch_sync, texts)

    def _embed_batch_sync(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._ensure_loaded()
        vectors = model.encode(  # type: ignore[attr-defined]
            texts,
            batch_size=self._batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result = [[float(x) for x in vector] for vector in vectors]
        for vector in result:
            if len(vector) != EMBEDDING_DIM:
                raise ValueError(
                    f"Embedder {self._model_name!r} produced a {len(vector)}-dim vector; "
                    f"contracts.models.EMBEDDING_DIM is {EMBEDDING_DIM}"
                )
        return result
