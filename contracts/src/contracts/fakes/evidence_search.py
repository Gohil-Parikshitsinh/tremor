from __future__ import annotations

from datetime import UTC, datetime

from contracts.interfaces import EvidenceSearch
from contracts.models import Evidence

# A tiny, fully synthetic corpus of "official" statements the fake can match
# against a query. Real evidence search (Phase B/agents) hits a search API instead.
_CORPUS: list[Evidence] = [
    Evidence(
        source="Fake Municipal Corporation Advisory",
        url="https://example-gov.test/advisories/water-quality",
        snippet="Routine testing on the date in question found no contamination in the "
        "municipal water supply; the claim circulating online is unconfirmed.",
        supports=False,
        retrieved_at=datetime(2026, 1, 1, 10, 0, tzinfo=UTC),
    ),
    Evidence(
        source="Fake Local Times",
        url="https://example-news.test/articles/market-dispute",
        snippet="Shopkeepers and the vendors' association confirm a dispute over stall "
        "placement escalated into a verbal altercation on Tuesday evening.",
        supports=True,
        retrieved_at=datetime(2026, 1, 2, 11, 0, tzinfo=UTC),
    ),
    Evidence(
        source="Fake Weather Service",
        url="https://example-gov.test/weather/bulletin",
        snippet="Heavy rainfall is expected over the next 48 hours; no related safety "
        "advisories have been issued.",
        supports=None,
        retrieved_at=datetime(2026, 1, 3, 6, 0, tzinfo=UTC),
    ),
]


class FakeEvidenceSearch:
    """Deterministic keyword match over a tiny static corpus.

    Satisfies the `EvidenceSearch` protocol; never calls a real search API.
    """

    async def search(self, query: str, *, max_results: int = 5) -> list[Evidence]:
        terms = [term for term in query.lower().split() if len(term) > 3]
        scored = [
            evidence
            for evidence in _CORPUS
            if any(term in evidence.snippet.lower() for term in terms)
        ]
        return (scored or list(_CORPUS))[:max_results]


_: EvidenceSearch = FakeEvidenceSearch()
