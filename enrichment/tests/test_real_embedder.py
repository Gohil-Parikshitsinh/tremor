from __future__ import annotations

import os

import pytest
from contracts.models import EMBEDDING_DIM
from enrichment.embedder import RealEmbedder

# The real bge-m3 model is ~2GB and must never be downloaded during routine
# `make test`/CI runs (see docs/ENRICHMENT.md and the Phase B brief). These
# tests only run when explicitly requested, after the model has already been
# fetched once (e.g. by eval/enrichment/run_eval.py).
_RUN_REAL = os.environ.get("TREMOR_RUN_REAL_MODEL_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not _RUN_REAL, reason="set TREMOR_RUN_REAL_MODEL_TESTS=1 to exercise the real bge-m3 model"
)


async def test_real_embedder_produces_correct_dimension() -> None:
    embedder = RealEmbedder()
    vector = await embedder.embed("Water supply in Anand got contaminated")
    assert len(vector) == EMBEDDING_DIM


async def test_real_embedder_normalises_vectors() -> None:
    embedder = RealEmbedder()
    vector = await embedder.embed("वडोदरा में पानी दूषित हो गया")
    norm = sum(x * x for x in vector) ** 0.5
    assert norm == pytest.approx(1.0, abs=1e-3)


async def test_real_embedder_batches() -> None:
    embedder = RealEmbedder()
    vectors = await embedder.embed_batch(["hello", "નમસ્તે", "नमस्ते"])
    assert len(vectors) == 3
    assert all(len(v) == EMBEDDING_DIM for v in vectors)
