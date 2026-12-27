from datetime import UTC, datetime
from uuid import uuid4

from contracts.fakes import FakeEnricher
from contracts.models import EnrichedItem, RawItem


def _raw_item(text: str) -> RawItem:
    return RawItem(
        id=uuid4(),
        source_id=uuid4(),
        external_id="x",
        text=text,
        language="en",
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        collected_at=datetime(2026, 1, 1, tzinfo=UTC),
        content_hash="deadbeef",
    )


async def test_enrich_produces_valid_model() -> None:
    enricher = FakeEnricher()
    item = _raw_item("Normal news about Surat city council.")
    enriched = await enricher.enrich(item)
    assert isinstance(enriched, EnrichedItem)
    assert enriched.item_id == item.id
    assert enriched.places[0].name == "Surat"
    assert enriched.location is not None


async def test_enrich_scores_inflammatory_text_higher() -> None:
    enricher = FakeEnricher()
    calm = await enricher.enrich(_raw_item("Weather is pleasant this week."))
    heated = await enricher.enrich(
        _raw_item("Mob planning to attack and burn the market, curfew expected.")
    )
    assert heated.inflammatory_score > calm.inflammatory_score
