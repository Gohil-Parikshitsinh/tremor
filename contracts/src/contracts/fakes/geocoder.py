from __future__ import annotations

from contracts.interfaces import Geocoder
from contracts.models import Place

# A small, built-in set of well-known Gujarat places (public geography, not personal
# data) so the fake can resolve mentions without reading fixtures/gazetteer_gujarat.csv.
# The real Geocoder (Phase B) is expected to query the full gazetteer table instead.
# keyword -> (canonical name, district, lat, lon)
_PLACE_TABLE: dict[str, tuple[str, str, float, float]] = {
    "ahmedabad": ("Ahmedabad", "Ahmedabad", 23.0225, 72.5714),
    "amdavad": ("Ahmedabad", "Ahmedabad", 23.0225, 72.5714),
    "surat": ("Surat", "Surat", 21.1702, 72.8311),
    "vadodara": ("Vadodara", "Vadodara", 22.3072, 73.1812),
    "baroda": ("Vadodara", "Vadodara", 22.3072, 73.1812),
    "rajkot": ("Rajkot", "Rajkot", 22.3039, 70.8022),
    "bhavnagar": ("Bhavnagar", "Bhavnagar", 21.7645, 72.1519),
    "jamnagar": ("Jamnagar", "Jamnagar", 22.4707, 70.0577),
    "gandhinagar": ("Gandhinagar", "Gandhinagar", 23.2156, 72.6369),
    "junagadh": ("Junagadh", "Junagadh", 21.5222, 70.4579),
    "anand": ("Anand", "Anand", 22.5645, 72.9289),
    "mehsana": ("Mehsana", "Mehsana", 23.5880, 72.3693),
    "bharuch": ("Bharuch", "Bharuch", 21.7051, 72.9959),
    "navsari": ("Navsari", "Navsari", 20.9467, 72.9520),
    "porbandar": ("Porbandar", "Porbandar", 21.6417, 69.6293),
}
_KNOWN_PLACES: dict[str, Place] = {
    key: Place(name=name, kind="city", district=district, lat=lat, lon=lon)
    for key, (name, district, lat, lon) in _PLACE_TABLE.items()
}


class FakeGeocoder:
    """Deterministic keyword-match geocoder. Satisfies the `Geocoder` protocol."""

    async def geocode(self, text: str, language: str = "en") -> list[Place]:
        lowered = text.lower()
        hits = [place for key, place in _KNOWN_PLACES.items() if key in lowered]
        # de-duplicate by resolved name, keep first match order
        seen: set[str] = set()
        result: list[Place] = []
        for place in hits:
            if place.name not in seen:
                seen.add(place.name)
                result.append(place)
        return result


_: Geocoder = FakeGeocoder()
