"""Gazetteer-backed Geocoder: implements `contracts.interfaces.Geocoder`.

No external geocoding API. Matches place names/aliases in English, Hindi
(Devanagari), Gujarati script and common romanisations against the real
`gazetteer` table (seeded by `make seed` from `fixtures/gazetteer_gujarat.csv`),
using exact token/substring matches first, then `pg_trgm` similarity above a
tuned threshold for likely misspellings. Ambiguous names (the same place name
appearing in more than one gazetteer row) are disambiguated using any district
also mentioned in the text; otherwise returned with lower confidence. Never
returns a place that isn't in the gazetteer.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from contracts.models import Place
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enrichment.config import get_settings
from enrichment.db import get_sessionmaker

# Most specific first: an "area"/"town" pin is more useful than its district's
# centroid, which is more useful than the state's. Used both to order a
# geocode() result and to pick EnrichedItem.location (the first/best entry).
_SPECIFICITY: dict[str, int] = {"area": 3, "town": 3, "city": 2, "district": 1, "state": 0}

_WORD_RE = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class GazetteerRow:
    """One row of the `gazetteer` table, loaded via plain SQL (no ORM)."""

    id: str
    name: str
    name_hi: str | None
    name_gu: str | None
    aliases: tuple[str, ...]
    kind: str
    district: str | None
    lat: float
    lon: float

    def all_names(self) -> tuple[str, ...]:
        names = [self.name]
        if self.name_hi:
            names.append(self.name_hi)
        if self.name_gu:
            names.append(self.name_gu)
        names.extend(self.aliases)
        return tuple(n for n in names if n)


def _fold(value: str) -> str:
    """Case-fold for matching. A no-op for scripts without case (Devanagari,
    Gujarati), which is exactly what we want: exact matching for those."""
    return value.casefold().strip()


def _row_from_mapping(mapping: RowMapping) -> GazetteerRow:
    return GazetteerRow(
        id=str(mapping["id"]),
        name=mapping["name"],
        name_hi=mapping["name_hi"],
        name_gu=mapping["name_gu"],
        aliases=tuple(mapping["aliases"] or []),
        kind=mapping["kind"],
        district=mapping["district"],
        lat=float(mapping["lat"]),
        lon=float(mapping["lon"]),
    )


async def load_gazetteer(session: AsyncSession) -> list[GazetteerRow]:
    result = await session.execute(
        text(
            "SELECT id, name, name_hi, name_gu, aliases, kind, district, "
            "ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lon "
            "FROM gazetteer"
        )
    )
    return [_row_from_mapping(row) for row in result.mappings()]


async def trigram_candidates(
    session: AsyncSession, token: str, threshold: float, limit: int = 3
) -> list[tuple[GazetteerRow, float]]:
    """pg_trgm similarity of `token` against every gazetteer `name` (English)."""
    result = await session.execute(
        text(
            "SELECT id, name, name_hi, name_gu, aliases, kind, district, "
            "ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lon, "
            "similarity(name, :token) AS sim "
            "FROM gazetteer "
            "WHERE similarity(name, :token) > :threshold "
            "ORDER BY sim DESC LIMIT :limit"
        ),
        {"token": token, "threshold": threshold, "limit": limit},
    )
    return [(_row_from_mapping(row), float(row["sim"])) for row in result.mappings()]


def find_exact_matches(text_in: str, rows: Sequence[GazetteerRow]) -> dict[str, list[GazetteerRow]]:
    """Every gazetteer name/alias (`name`, `name_hi`, `name_gu`, or an alias)
    that appears as a whole-word/phrase match in `text_in` -> candidate rows
    sharing that exact name. Longest names are tried first so a multi-word
    name (e.g. "Chhota Udaipur") wins over any shorter coincidental overlap."""
    folded_text = _fold(text_in)
    name_pairs = sorted(
        {(_fold(name), name) for row in rows for name in row.all_names()},
        key=lambda pair: len(pair[1]),
        reverse=True,
    )
    matches: dict[str, list[GazetteerRow]] = {}
    for folded_name, original_name in name_pairs:
        if not folded_name:
            continue
        if folded_name.isascii():
            # Latin script: require word boundaries so e.g. "Anand" doesn't
            # match inside an unrelated longer word like "Anandpur".
            pattern = r"(?<!\w)" + re.escape(folded_name) + r"(?!\w)"
            found = re.search(pattern, folded_text, flags=re.UNICODE) is not None
        else:
            # Devanagari/Gujarati: postpositions routinely attach to the noun
            # with no space (e.g. Gujarati "વડોદરામાં" = "વડોદરા" + "માં"), so a
            # plain substring match is used instead of a word-boundary one.
            found = folded_name in folded_text
        if found:
            matches[original_name] = [
                row for row in rows if folded_name in {_fold(n) for n in row.all_names()}
            ]
    return matches


def disambiguate(
    candidates: Sequence[GazetteerRow], matched_name: str, text_in: str
) -> tuple[GazetteerRow, float]:
    """Pick one row among several sharing `matched_name`. If exactly one
    candidate's district (or another of its names) is also separately
    mentioned in the text, prefer it with full confidence; otherwise fall back
    to a deterministic pick with reduced confidence."""
    if len(candidates) == 1:
        return candidates[0], 1.0
    folded_text = _fold(text_in)
    folded_matched = _fold(matched_name)

    def district_mentioned(row: GazetteerRow) -> bool:
        if not row.district or _fold(row.district) == folded_matched:
            return False
        return bool(re.search(r"(?<!\w)" + re.escape(_fold(row.district)) + r"(?!\w)", folded_text))

    district_matches = [c for c in candidates if district_mentioned(c)]
    if len(district_matches) == 1:
        return district_matches[0], 1.0
    # Still ambiguous: deterministic (lowest id) pick, lowered confidence.
    best = sorted(candidates, key=lambda c: c.id)[0]
    return best, 0.5


def extract_candidate_tokens(text_in: str, min_length: int) -> list[str]:
    """Tokens worth a trigram lookup: capitalized Latin words (likely proper
    nouns) or any non-ASCII word (Devanagari/Gujarati has no case to lean on)."""
    tokens = _WORD_RE.findall(text_in)
    out = []
    for tok in tokens:
        if len(tok) < min_length:
            continue
        if (tok[0].isupper() and tok.isascii()) or not tok.isascii():
            out.append(tok)
    return out


class GazetteerGeocoder:
    """Satisfies `contracts.interfaces.Geocoder`. Caches the (small) gazetteer
    table in memory per instance; exact matching never touches the database."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        threshold: float | None = None,
        min_token_length: int | None = None,
    ) -> None:
        settings = get_settings()
        self._session_factory = session_factory or get_sessionmaker()
        self._threshold = (
            threshold if threshold is not None else settings.geocoder_trigram_threshold
        )
        self._min_token_length = (
            min_token_length if min_token_length is not None else settings.geocoder_min_token_length
        )
        self._rows_cache: list[GazetteerRow] | None = None

    async def _rows(self) -> list[GazetteerRow]:
        if self._rows_cache is None:
            async with self._session_factory() as session:
                self._rows_cache = await load_gazetteer(session)
        return self._rows_cache

    async def geocode(self, text: str, language: str = "en") -> list[Place]:
        rows = await self._rows()
        if not rows:
            return []

        exact = find_exact_matches(text, rows)
        resolved: dict[str, tuple[GazetteerRow, float]] = {}
        for matched_name, candidates in exact.items():
            row, confidence = disambiguate(candidates, matched_name, text)
            if confidence >= 1.0:
                # Matching the row's own canonical `name` is more certain than
                # matching via an alias or a name_hi/name_gu translation.
                confidence = 1.0 if _fold(matched_name) == _fold(row.name) else 0.9
            existing = resolved.get(row.id)
            if existing is None or existing[1] < confidence:
                resolved[row.id] = (row, confidence)

        matched_folds = {_fold(name) for name in exact}
        unmatched_tokens = {
            tok for tok in extract_candidate_tokens(text, self._min_token_length)
            if _fold(tok) not in matched_folds
        }
        if unmatched_tokens:
            async with self._session_factory() as session:
                for token in unmatched_tokens:
                    trigram_matches = await trigram_candidates(session, token, self._threshold)
                    for row, similarity in trigram_matches:
                        existing = resolved.get(row.id)
                        if existing is None or existing[1] < similarity:
                            resolved[row.id] = (row, min(similarity, 1.0))

        places = [
            Place(
                name=row.name,
                kind=row.kind,  # type: ignore[arg-type]
                district=row.district,
                lat=row.lat,
                lon=row.lon,
                confidence=round(confidence, 3),
            )
            for row, confidence in resolved.values()
        ]
        places.sort(key=lambda p: (-p.confidence, -_SPECIFICITY.get(p.kind, 0), p.name))
        return places


def most_specific_location(places: Sequence[Place]) -> tuple[float, float] | None:
    """EnrichedItem.location: the highest-confidence, most-specific place's
    (lon, lat), assuming `places` is already sorted as `geocode()` returns it."""
    for place in places:
        if place.lat is not None and place.lon is not None:
            return (place.lon, place.lat)
    return None
