"""Lightweight, rule-based entity extraction: no NER model.

Entities = places (from the `Geocoder`, re-exposed as `LOCATION` entities) +
a small keyword/regex layer for organisations and events, plus a Western
two-capitalized-word heuristic for person names.

Known gaps (documented here rather than hidden): the person heuristic only
catches names written in Title Case Latin script, so it misses most Hindi-
and Gujarati-script person names, and single-word names; organisation
detection is keyword/suffix-based (e.g. "X Municipal Corporation") and will
miss organisations that don't follow one of these patterns; event detection
is a fixed keyword list, not open-vocabulary. A real multilingual NER model
would close these gaps — left as a documented limitation for Phase E/eval to
weigh against the cost of adding another CPU model to the enrichment path.
"""

from __future__ import annotations

import re

from contracts.models import Entity, Place

_ORG_PHRASE_RE = re.compile(
    r"\b([A-Z][a-zA-Z]*(?:\s+[A-Z][a-zA-Z]*)*\s+"
    r"(?:Municipal Corporation|Corporation|Nagar Nigam|Municipality|Police|Party|Department))\b"
)
_ORG_KEYWORDS_HI_GU: tuple[str, ...] = (
    "नगर निगम",
    "નગર નિગમ",
    "પોલીસ",
    "पुलिस",
    "પાલિકા",
    "पालिका",
)
_EVENT_KEYWORDS: tuple[str, ...] = (
    "tournament",
    "festival",
    "protest",
    "rally",
    "meeting",
    "accident",
    "fire",
    "flood",
    "curfew",
    "strike",
    "bandh",
    "procession",
    "dispute",
    "clash",
    "riot",
    "त्योहार",
    "विरोध",
    "हड़ताल",
    "दुर्घटना",
    "आग",
    "बाढ़",
    "તહેવાર",
    "વિરોધ",
    "હડતાલ",
    "અકસ્માત",
    "આગ",
    "પૂર",
)

_TWO_WORD_NAME_RE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\b")


def _event_entities(text_in: str) -> list[Entity]:
    out: list[Entity] = []
    for keyword in _EVENT_KEYWORDS:
        haystack = text_in if not keyword.isascii() else text_in.lower()
        needle = keyword if not keyword.isascii() else keyword.lower()
        idx = haystack.find(needle)
        if idx >= 0:
            out.append(Entity(text=keyword, type="EVENT", start=idx, end=idx + len(needle)))
    return out


def _org_entities(text_in: str) -> list[Entity]:
    out: list[Entity] = []
    for match in _ORG_PHRASE_RE.finditer(text_in):
        out.append(Entity(text=match.group(1), type="ORG", start=match.start(), end=match.end()))
    for keyword in _ORG_KEYWORDS_HI_GU:
        idx = text_in.find(keyword)
        if idx >= 0:
            out.append(Entity(text=keyword, type="ORG", start=idx, end=idx + len(keyword)))
    return out


def _person_entities(text_in: str, exclude_texts: set[str]) -> list[Entity]:
    out: list[Entity] = []
    for match in _TWO_WORD_NAME_RE.finditer(text_in):
        candidate = match.group(1)
        if candidate in exclude_texts:
            continue
        if any(candidate in other or other in candidate for other in exclude_texts):
            continue
        out.append(Entity(text=candidate, type="PERSON", start=match.start(), end=match.end()))
    return out


def extract_entities(text_in: str, places: list[Place]) -> list[Entity]:
    """Places (as `LOCATION` entities) + rule-based organisation/event/person
    mentions, deduplicated by (text, type)."""
    place_names = {place.name for place in places}
    entities: list[Entity] = [Entity(text=place.name, type="LOCATION") for place in places]

    org_entities = _org_entities(text_in)
    entities.extend(org_entities)
    entities.extend(_event_entities(text_in))

    exclude = place_names | {entity.text for entity in org_entities}
    entities.extend(_person_entities(text_in, exclude))

    seen: set[tuple[str, str]] = set()
    deduped: list[Entity] = []
    for entity in entities:
        key = (entity.text, entity.type)
        if key not in seen:
            seen.add(key)
            deduped.append(entity)
    return deduped
