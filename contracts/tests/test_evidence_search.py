from contracts.fakes import FakeEvidenceSearch
from contracts.models import Evidence


async def test_search_matches_keyword() -> None:
    search = FakeEvidenceSearch()
    results = await search.search("water contamination")
    assert results
    assert all(isinstance(r, Evidence) for r in results)
    assert any("water" in r.snippet.lower() for r in results)


async def test_search_respects_max_results() -> None:
    search = FakeEvidenceSearch()
    results = await search.search("water market weather", max_results=1)
    assert len(results) == 1
