from __future__ import annotations

import re

from contracts.fakes.embedder import FakeEmbedder
from contracts.fakes.geocoder import FakeGeocoder
from contracts.interfaces import Enricher
from contracts.models import EnrichedItem, Entity, RawItem

# Generic risk-carrying words, chosen to flag *what a post claims* (an unverified
# claim, a call to action, hostile language) rather than *who it is about*. Never
# add a religion, caste, community or party name here.
_INFLAMMATORY_WORDS = (
    "attack",
    "riot",
    "clash",
    "burn",
    "revenge",
    "kill",
    "weapon",
    "mob",
    "curfew",
    "boycott",
)
_TOXIC_WORDS = (
    "hate",
    "idiot",
    "traitor",
    "scum",
    "shut up",
    "disgusting",
)
_CAPITALIZED_WORD = re.compile(r"\b[A-Z][a-zA-Z]{2,}\b")


def _keyword_score(text: str, words: tuple[str, ...]) -> float:
    lowered = text.lower()
    hits = sum(1 for word in words if word in lowered)
    return min(1.0, hits / 3)


class FakeEnricher:
    """Deterministic stand-in for Phase B's enrichment pipeline.

    Satisfies the `Enricher` protocol by composing `FakeEmbedder` and `FakeGeocoder`
    and scoring text with plain keyword lists. No model download, no network.
    """

    def __init__(
        self, embedder: FakeEmbedder | None = None, geocoder: FakeGeocoder | None = None
    ) -> None:
        self._embedder = embedder or FakeEmbedder()
        self._geocoder = geocoder or FakeGeocoder()

    async def enrich(self, item: RawItem) -> EnrichedItem:
        embedding = await self._embedder.embed(item.text)
        places = await self._geocoder.geocode(item.text, language=item.language)

        entities = [Entity(text=place.name, type="LOCATION") for place in places]
        entities += [
            Entity(text=match.group(), type="UNKNOWN")
            for match in _CAPITALIZED_WORD.finditer(item.text)
            if match.group() not in {place.name for place in places}
        ]

        location: tuple[float, float] | None = None
        if places and places[0].lat is not None and places[0].lon is not None:
            location = (places[0].lon, places[0].lat)

        return EnrichedItem(
            item_id=item.id,
            embedding=embedding,
            places=places,
            location=location,
            entities=entities,
            inflammatory_score=_keyword_score(item.text, _INFLAMMATORY_WORDS),
            toxicity_score=_keyword_score(item.text, _TOXIC_WORDS),
            model_versions={"embedder": "fake-v1", "geocoder": "fake-v1", "enricher": "fake-v1"},
        )


_: Enricher = FakeEnricher()
