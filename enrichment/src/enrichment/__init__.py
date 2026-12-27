"""Phase B: real Enricher, Geocoder, Embedder and scoring for Tremor.

Kept as its own uv workspace package (not part of `api` or `worker`) so the
heavy ML dependencies (torch, transformers, sentence-transformers) stay out of
`api`'s dependency set. `worker/src/worker/tasks/enrich.py` is the only place
that wires this package into the Celery app.
"""

from __future__ import annotations

from enrichment.enricher import RealEnricher
from enrichment.entities import extract_entities
from enrichment.geocoder import GazetteerGeocoder
from enrichment.scoring import inflammatory_score

__all__ = [
    "GazetteerGeocoder",
    "RealEnricher",
    "extract_entities",
    "inflammatory_score",
]
