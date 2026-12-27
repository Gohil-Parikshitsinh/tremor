"""Protocol interfaces every later phase implements against.

Phase A (Ingestion) implements Connector.
Phase B (Enrichment) implements Enricher, Geocoder, Embedder, StoryDetector, SignalDetector.
Phase B/agents (Verification) implements Verifier, LLMClient, EvidenceSearch.

Phase 0 ships only `contracts/fakes/` implementations of these, so every later phase
and the dashboard/labelling tool can be developed and tested before the real thing exists.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from contracts.models import (
    AlertCandidate,
    EnrichedItem,
    Evidence,
    Place,
    RawItem,
    Signal,
    Story,
)


@runtime_checkable
class Connector(Protocol):
    """Fetches new raw items from one external source since a given time."""

    async def fetch(self, since: datetime) -> list[RawItem]: ...


@runtime_checkable
class Enricher(Protocol):
    """Turns a RawItem into an EnrichedItem: embedding, entities, scores."""

    async def enrich(self, item: RawItem) -> EnrichedItem: ...


@runtime_checkable
class Geocoder(Protocol):
    """Resolves place mentions in text to gazetteer-backed Places."""

    async def geocode(self, text: str, language: str = "en") -> list[Place]: ...


@runtime_checkable
class Embedder(Protocol):
    """Produces fixed-dimension embeddings for text."""

    async def embed(self, text: str) -> list[float]: ...

    async def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


@runtime_checkable
class StoryDetector(Protocol):
    """Assigns an enriched item to a new or existing story cluster."""

    async def assign(self, item: EnrichedItem, candidate_stories: list[Story]) -> Story: ...


@runtime_checkable
class SignalDetector(Protocol):
    """Derives rising-tension signals (spikes, provocative language, ...) for a story."""

    async def detect(self, story: Story, items: list[EnrichedItem]) -> list[Signal]: ...


@runtime_checkable
class LLMClient(Protocol):
    """A minimal chat-completion client, used by the verification agents."""

    async def complete(
        self, prompt: str, *, system: str | None = None, temperature: float = 0.0
    ) -> str: ...


@runtime_checkable
class EvidenceSearch(Protocol):
    """Searches for corroborating or contradicting evidence for a claim."""

    async def search(self, query: str, *, max_results: int = 5) -> list[Evidence]: ...


@runtime_checkable
class Verifier(Protocol):
    """Runs the LangGraph verification graph over a story and its evidence."""

    async def verify(self, story: Story, evidence: list[Evidence]) -> AlertCandidate: ...
