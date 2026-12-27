from __future__ import annotations

import pytest
from enrichment.geocoder import (
    GazetteerGeocoder,
    GazetteerRow,
    disambiguate,
    most_specific_location,
)


@pytest.fixture
async def geocoder() -> GazetteerGeocoder:
    return GazetteerGeocoder()


async def test_english_script(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("Water supply in Vadodara got contaminated", language="en")
    assert any(p.name == "Vadodara" for p in places)


async def test_hindi_script(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("वडोदरा में पानी दूषित हो गया", language="hi")
    assert any(p.name == "Vadodara" for p in places)


async def test_gujarati_script(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("વડોદરામાં પાણી દૂષિત થયું", language="gu")
    assert any(p.name == "Vadodara" for p in places)


async def test_alias_baroda_resolves_to_vadodara(geocoder: GazetteerGeocoder) -> None:
    text = "Heard the water supply in Baroda is contaminated"
    places = await geocoder.geocode(text, language="en")
    names = {p.name for p in places}
    assert "Vadodara" in names
    # alias match is slightly less confident than a canonical-name match.
    vadodara = next(p for p in places if p.name == "Vadodara")
    assert vadodara.confidence == pytest.approx(0.9)


async def test_alias_amdavad_resolves_to_ahmedabad(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("Amdavad traffic police issued an advisory", language="en")
    assert any(p.name == "Ahmedabad" for p in places)


async def test_misspelling_fuzzy_matches(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("Sabko bolo Vadodra ka tap water mat piyo", language="hinglish")
    names = {p.name for p in places}
    assert "Vadodara" in names
    vadodara = next(p for p in places if p.name == "Vadodara")
    assert 0.0 < vadodara.confidence < 1.0


async def test_sentence_with_no_place(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("The weather today is pleasant and sunny.", language="en")
    assert places == []


async def test_place_outside_gujarat_not_returned(geocoder: GazetteerGeocoder) -> None:
    places = await geocoder.geocode("Mumbai and Delhi traffic was heavy today", language="en")
    assert places == []


async def test_district_mention_disambiguates_correctly() -> None:
    """Pure-function test: two gazetteer rows share a name but sit in
    different districts; the district also mentioned in the text should
    win, with full confidence."""
    candidate_a = GazetteerRow(
        id="a",
        name="Example Town",
        name_hi=None,
        name_gu=None,
        aliases=(),
        kind="town",
        district="Alpha",
        lat=1.0,
        lon=1.0,
    )
    candidate_b = GazetteerRow(
        id="b",
        name="Example Town",
        name_hi=None,
        name_gu=None,
        aliases=(),
        kind="town",
        district="Beta",
        lat=2.0,
        lon=2.0,
    )
    row, confidence = disambiguate(
        [candidate_a, candidate_b], "Example Town", "Example Town, in Beta district, is flooded"
    )
    assert row.id == "b"
    assert confidence == 1.0


async def test_ambiguous_name_without_district_context_lowers_confidence() -> None:
    candidate_a = GazetteerRow(
        id="a",
        name="Example Town",
        name_hi=None,
        name_gu=None,
        aliases=(),
        kind="town",
        district="Alpha",
        lat=1.0,
        lon=1.0,
    )
    candidate_b = GazetteerRow(
        id="b",
        name="Example Town",
        name_hi=None,
        name_gu=None,
        aliases=(),
        kind="town",
        district="Beta",
        lat=2.0,
        lon=2.0,
    )
    row, confidence = disambiguate(
        [candidate_a, candidate_b], "Example Town", "Example Town is flooded again"
    )
    assert confidence < 1.0
    # Deterministic pick (lowest id), not a crash or an empty result.
    assert row.id == "a"


def test_most_specific_location_picks_first_place_with_coords() -> None:
    from contracts.models import Place

    places = [
        Place(name="Gujarat", kind="state", lat=22.0, lon=71.0, confidence=0.5),
        Place(name="Anand", kind="district", lat=22.5645, lon=72.9289, confidence=1.0),
    ]
    # geocode() already sorts by confidence desc; most_specific_location just
    # takes the first entry with coordinates, as (lon, lat).
    assert most_specific_location(places) == (71.0, 22.0)
    assert most_specific_location([]) is None


async def test_never_returns_a_place_missing_from_the_gazetteer(
    geocoder: GazetteerGeocoder,
) -> None:
    text = "Anand aur Vadodara dono jagah paani ki samasya hai, Mumbai mein nahi"
    places = await geocoder.geocode(text, language="hinglish")
    names = {p.name for p in places}
    assert names <= {"Anand", "Vadodara"}
    assert "Mumbai" not in names
