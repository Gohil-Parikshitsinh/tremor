"""Real Enricher: implements `contracts.interfaces.Enricher`.

Composes the Embedder (text -> embedding), `GazetteerGeocoder` (text ->
places -> location), rule-based entity extraction, and the toxicity +
inflammatory scores into one validated `EnrichedItem` per `RawItem`.
Pydantic's `Field` constraints on `EnrichedItem` (embedding length ==
EMBEDDING_DIM, both scores in [0, 1]) mean construction itself raises if
anything here produced an invalid value — see docs/ENRICHMENT.md.
"""

from __future__ import annotations

import asyncio

from contracts.fakes.embedder import FakeEmbedder
from contracts.interfaces import Embedder, Geocoder
from contracts.models import EnrichedItem, RawItem

from enrichment.config import get_settings
from enrichment.embedder import RealEmbedder
from enrichment.entities import extract_entities
from enrichment.geocoder import GazetteerGeocoder, most_specific_location
from enrichment.scoring import LEXICON_VERSION, inflammatory_score
from enrichment.toxicity import ToxicityClassifier, get_toxicity_classifier


def build_embedder() -> Embedder:
    """`EMBEDDER=fake` (the default; always used in tests/CI) or `bge-m3`."""
    settings = get_settings()
    if settings.embedder == "fake":
        return FakeEmbedder()
    return RealEmbedder()


class RealEnricher:
    def __init__(
        self,
        embedder: Embedder | None = None,
        geocoder: Geocoder | None = None,
        toxicity_classifier: ToxicityClassifier | None = None,
    ) -> None:
        self._embedder = embedder or build_embedder()
        self._geocoder = geocoder or GazetteerGeocoder()
        self._toxicity = toxicity_classifier or get_toxicity_classifier()

    async def enrich(self, item: RawItem) -> EnrichedItem:
        settings = get_settings()
        embedding = await self._embedder.embed(item.text)
        places = await self._geocoder.geocode(item.text, language=item.language)
        entities = extract_entities(item.text, places)
        toxicity = await asyncio.to_thread(self._toxicity.score, item.text)
        inflammatory = inflammatory_score(item.text, toxicity)
        location = most_specific_location(places)

        model_versions = {
            "embedder": settings.embedder_model_name if settings.embedder != "fake" else "fake-v1",
            "geocoder": "gazetteer-v1",
            "toxicity": (
                settings.toxicity_model_name
                if settings.toxicity_classifier != "fake"
                else "fake-v1"
            ),
            "lexicon": LEXICON_VERSION,
        }

        return EnrichedItem(
            item_id=item.id,
            embedding=embedding,
            places=places,
            location=location,
            entities=entities,
            inflammatory_score=inflammatory,
            toxicity_score=toxicity,
            model_versions=model_versions,
        )
