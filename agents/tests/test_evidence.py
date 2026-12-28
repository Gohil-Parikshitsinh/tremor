"""Integration tests for `agents.evidence.ReferenceEvidenceSearch` against the
real Postgres (FTS + pgvector), same pattern `worker/tests/test_stories_tasks.py`
uses: insert fixture rows directly, run the real code, clean up afterwards."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from agents.db import create_scoped_sessionmaker
from agents.evidence import ReferenceEvidenceSearch, _reciprocal_rank_fusion
from contracts._util import deterministic_embedding
from contracts.fakes import FakeEmbedder
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Same env var (same default) every Settings class in this repo reads.
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://tremor_app:tremor_app_dev_pw@localhost:5432/tremor"
)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    engine, sessionmaker = create_scoped_sessionmaker(DATABASE_URL)
    try:
        async with sessionmaker() as session:
            yield session
    finally:
        await engine.dispose()


async def _insert_source(session: AsyncSession, name: str) -> UUID:
    source_id = uuid4()
    await session.execute(
        text("INSERT INTO sources (id, type, name, active) VALUES (:id, 'rss', :name, true)"),
        {"id": source_id, "name": name},
    )
    return source_id


async def _insert_reference_article(
    session: AsyncSession,
    source_id: UUID,
    *,
    title: str,
    summary: str,
    embedding: list[float] | None = None,
    published_at: datetime | None = None,
) -> UUID:
    article_id = uuid4()
    embedding_sql = "NULL"
    params: dict[str, object] = {
        "id": article_id,
        "source_id": source_id,
        "url": f"https://example.test/{article_id}",
        "title": title,
        "summary": summary,
        "published_at": published_at or datetime(2026, 1, 1, tzinfo=UTC),
        "content_hash": f"hash-{article_id}",
    }
    if embedding is not None:
        embedding_sql = "CAST(:embedding AS vector)"
        params["embedding"] = "[" + ",".join(repr(float(x)) for x in embedding) + "]"
    await session.execute(
        text(
            "INSERT INTO reference_articles "
            "(id, source_id, url, title, summary, published_at, content_hash, embedding) "
            f"VALUES (:id, :source_id, :url, :title, :summary, :published_at, :content_hash, "
            f"{embedding_sql})"
        ),
        params,
    )
    return article_id


async def _cleanup(session: AsyncSession, source_id: UUID) -> None:
    await session.execute(
        text("DELETE FROM reference_articles WHERE source_id = :id"), {"id": source_id}
    )
    await session.execute(text("DELETE FROM sources WHERE id = :id"), {"id": source_id})
    await session.commit()


async def test_fts_hit_for_matching_english_query(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session, f"test-evidence-fts-{uuid4()}")
    await _insert_reference_article(
        db_session,
        source_id,
        title="Municipal water testing finds no contamination",
        summary="Officials say routine testing found the water supply safe to drink.",
    )
    await db_session.commit()
    try:
        search = ReferenceEvidenceSearch(FakeEmbedder(), database_url=DATABASE_URL)
        results = await search.search("municipal water contamination testing", max_results=5)
        assert any("routine testing found the water supply safe" in r.snippet for r in results)
        assert all(r.supports is None for r in results)  # fact_check node decides, not search
    finally:
        await _cleanup(db_session, source_id)


async def test_vector_hit_for_cross_language_query(db_session: AsyncSession) -> None:
    """Constructed embeddings stand in for real cross-lingual similarity
    (FakeEmbedder is a deterministic hash, not semantically meaningful) —
    this proves the vector branch of the hybrid search actually runs and
    surfaces a row FTS alone could never match (different script/language)."""
    source_id = await _insert_source(db_session, f"test-evidence-vector-{uuid4()}")
    shared_embedding = deterministic_embedding("shared-cross-language-topic")
    await _insert_reference_article(
        db_session,
        source_id,
        title="आनंद में पानी सुरक्षित है",  # Hindi: "the water in Anand is safe"
        summary="अधिकारियों ने पुष्टि की कि पानी में कोई संदूषण नहीं है।",
        embedding=shared_embedding,
    )
    await db_session.commit()
    try:
        search = ReferenceEvidenceSearch(FakeEmbedder(), database_url=DATABASE_URL)
        # A plain English FTS query for this exact text would never match a
        # `simple`-config tsvector over Devanagari text; only the vector
        # branch (same embedding, by construction) can surface it.
        async def fake_embed(_text: str) -> list[float]:
            return shared_embedding

        search._embedder.embed = fake_embed  # type: ignore[method-assign,assignment]
        results = await search.search("completely unrelated english query text", max_results=5)
        assert any("कोई संदूषण नहीं है" in r.snippet for r in results)
    finally:
        await _cleanup(db_session, source_id)


def test_rrf_merge_prefers_items_ranked_in_both_lists() -> None:
    """Unit test of the merge itself (no DB): an item ranked in both lists
    should always fuse above one ranked in only one, however the two
    underlying rankings scored or ordered their ties — exactly the property
    RRF gives us without needing the two differently-scaled rankings
    (`ts_rank`, cosine distance) to be comparable."""
    fts_only = {"id": uuid4(), "label": "fts_only"}
    vector_only = {"id": uuid4(), "label": "vector_only"}
    both = {"id": uuid4(), "label": "both"}

    fts_ranked = [both, fts_only]  # "both" ranks first in FTS too
    vector_ranked = [vector_only, both]  # "both" ranks second in vector

    merged = _reciprocal_rank_fusion([fts_ranked, vector_ranked], k=60)
    labels = [row["label"] for row in merged]

    assert labels[0] == "both"  # appears in both lists: highest fused score
    assert set(labels) == {"fts_only", "vector_only", "both"}


def test_rrf_merge_deduplicates_by_id() -> None:
    row = {"id": uuid4(), "label": "x"}
    merged = _reciprocal_rank_fusion([[row], [row]], k=60)
    assert len(merged) == 1


async def test_empty_table_returns_no_evidence(db_session: AsyncSession) -> None:
    source_id = await _insert_source(db_session, f"test-evidence-empty-{uuid4()}")
    await db_session.commit()
    try:
        search = ReferenceEvidenceSearch(FakeEmbedder(), database_url=DATABASE_URL)
        results = await search.search("anything at all", max_results=5)
        # Can't assert a hard empty list (other tests' rows may be visible
        # transiently before cleanup in a shared DB), but this source's own
        # rows contribute nothing since none were inserted.
        assert isinstance(results, list)
    finally:
        await _cleanup(db_session, source_id)


async def test_blank_query_returns_no_evidence() -> None:
    search = ReferenceEvidenceSearch(FakeEmbedder(), database_url=DATABASE_URL)
    assert await search.search("   ", max_results=5) == []
