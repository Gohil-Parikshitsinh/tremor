from contracts.fakes import FakeGeocoder
from contracts.models import Place


async def test_geocode_finds_known_city() -> None:
    geocoder = FakeGeocoder()
    places = await geocoder.geocode("Traffic is bad near Surat today.")
    assert places == [Place(name="Surat", kind="city", district="Surat", lat=21.1702, lon=72.8311)]


async def test_geocode_handles_alias() -> None:
    geocoder = FakeGeocoder()
    places = await geocoder.geocode("Baroda market was busy.")
    assert places[0].name == "Vadodara"


async def test_geocode_returns_empty_for_no_match() -> None:
    geocoder = FakeGeocoder()
    assert await geocoder.geocode("Nothing geographic here.") == []
