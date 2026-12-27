from __future__ import annotations

from contracts.models import Place
from enrichment.entities import extract_entities


def test_places_become_location_entities() -> None:
    places = [Place(name="Anand", kind="district", lat=22.5645, lon=72.9289, confidence=1.0)]
    entities = extract_entities("Water in Anand is contaminated", places)
    assert any(e.type == "LOCATION" and e.text == "Anand" for e in entities)


def test_organisation_keyword_pattern() -> None:
    text = "Anand Municipal Corporation issues statement: no contamination found."
    entities = extract_entities(text, places=[])
    orgs = [e for e in entities if e.type == "ORG"]
    assert any("Municipal Corporation" in e.text for e in orgs)


def test_event_keyword_detected() -> None:
    text = "A protest is planned near the market tomorrow morning."
    entities = extract_entities(text, places=[])
    assert any(e.type == "EVENT" and e.text == "protest" for e in entities)


def test_entities_deduplicated() -> None:
    places = [Place(name="Anand", kind="district", lat=22.5645, lon=72.9289, confidence=1.0)]
    text = "Anand Anand Anand water contamination"
    entities = extract_entities(text, places)
    location_entities = [e for e in entities if e.type == "LOCATION" and e.text == "Anand"]
    assert len(location_entities) == 1


def test_org_phrase_excluded_from_person_entities() -> None:
    text = "Anand Municipal Corporation issues statement today"
    entities = extract_entities(text, places=[])
    persons = [e for e in entities if e.type == "PERSON"]
    assert not any("Anand Municipal" in e.text for e in persons)
