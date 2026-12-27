from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from contracts.fakes.embedder import FakeEmbedder
from contracts.models import EMBEDDING_DIM, RawItem
from enrichment.enricher import RealEnricher
from enrichment.geocoder import GazetteerGeocoder
from enrichment.toxicity import FakeToxicityClassifier


def _item(text: str, language: str = "en") -> RawItem:
    now = datetime.now(UTC)
    return RawItem(
        id=uuid4(),
        source_id=uuid4(),
        external_id="test-1",
        text=text,
        language=language,  # type: ignore[arg-type]
        published_at=now,
        collected_at=now,
        content_hash="deadbeef",
    )


async def test_enrich_produces_valid_enriched_item() -> None:
    enricher = RealEnricher(
        embedder=FakeEmbedder(),
        geocoder=GazetteerGeocoder(),
        toxicity_classifier=FakeToxicityClassifier(),
    )
    item = _item("URGENT: water supply in Anand got contaminated, share before it is deleted!!")
    enriched = await enricher.enrich(item)

    assert enriched.item_id == item.id
    assert len(enriched.embedding) == EMBEDDING_DIM
    assert 0.0 <= enriched.inflammatory_score <= 1.0
    assert 0.0 <= enriched.toxicity_score <= 1.0
    assert any(p.name == "Anand" for p in enriched.places)
    assert enriched.location is not None
    assert enriched.model_versions  # non-empty
    assert "lexicon" in enriched.model_versions


async def test_enrich_is_idempotent_in_shape_across_calls() -> None:
    """Enriching the same text twice yields the same embedding and scores —
    the fakes are deterministic, matching what the real models should do for
    the worker task's idempotency requirement."""
    enricher = RealEnricher(
        embedder=FakeEmbedder(),
        geocoder=GazetteerGeocoder(),
        toxicity_classifier=FakeToxicityClassifier(),
    )
    item = _item("Routine weather update: light rain expected this evening")
    first = await enricher.enrich(item)
    second = await enricher.enrich(item)
    assert first.embedding == second.embedding
    assert first.inflammatory_score == second.inflammatory_score
    assert first.toxicity_score == second.toxicity_score


async def test_enrich_handles_text_with_no_places() -> None:
    enricher = RealEnricher(
        embedder=FakeEmbedder(),
        geocoder=GazetteerGeocoder(),
        toxicity_classifier=FakeToxicityClassifier(),
    )
    item = _item("Just a normal day, nothing much happening.")
    enriched = await enricher.enrich(item)
    assert enriched.places == []
    assert enriched.location is None
