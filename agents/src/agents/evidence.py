"""Real `EvidenceSearch`: hybrid full-text + vector search over
`reference_articles`, merged with Reciprocal Rank Fusion (RRF).

Claims often appear in Gujarati or Hindi while fact-checks are written in
English; Postgres full-text search (`simple` config, so Hindi/Gujarati text
is tokenised on whitespace rather than English-stemmed — see
docs/CONTRACTS.md) alone can't bridge that language gap, but cosine
similarity between `bge-m3` embeddings (trained for cross-lingual dense
retrieval) can. RRF is used instead of trying to make the two very
differently-scaled rankings (`ts_rank`, cosine distance) comparable: it only
needs each list's *rank order*, not its scores, and is the standard way to
merge rankings from heterogeneous retrieval signals.

Never fetches a full web page: every `Evidence.snippet` is built only from
the stored `reference_articles.title`/`summary` columns (written once, at
ingestion time, by `ReferenceFeedConnector` — Phase A2).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from contracts.interfaces import Embedder, EvidenceSearch
from contracts.models import Evidence
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agents.config import Settings, get_settings
from agents.db import create_scoped_sessionmaker


def _embedding_literal(embedding: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in embedding) + "]"


async def _fts_search(
    session: AsyncSession, query: str, limit: int
) -> list[dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT ra.id, ra.url, ra.title, ra.summary, ra.published_at, s.name AS source_name, "
            "ts_rank(to_tsvector('simple', coalesce(ra.title, '') || ' ' || "
            "coalesce(ra.summary, '')), plainto_tsquery('simple', :q)) AS rank "
            "FROM reference_articles ra JOIN sources s ON s.id = ra.source_id "
            "WHERE to_tsvector('simple', coalesce(ra.title, '') || ' ' || "
            "coalesce(ra.summary, '')) @@ plainto_tsquery('simple', :q) "
            "ORDER BY rank DESC LIMIT :limit"
        ),
        {"q": query, "limit": limit},
    )
    return [dict(row) for row in result.mappings().all()]


async def _vector_search(
    session: AsyncSession, embedding: list[float], limit: int
) -> list[dict[str, Any]]:
    result = await session.execute(
        text(
            "SELECT ra.id, ra.url, ra.title, ra.summary, ra.published_at, s.name AS source_name "
            "FROM reference_articles ra JOIN sources s ON s.id = ra.source_id "
            "WHERE ra.embedding IS NOT NULL "
            "ORDER BY ra.embedding <=> CAST(:qvec AS vector) LIMIT :limit"
        ),
        {"qvec": _embedding_literal(embedding), "limit": limit},
    )
    return [dict(row) for row in result.mappings().all()]


def _reciprocal_rank_fusion(
    ranked_lists: list[list[dict[str, Any]]], *, k: int
) -> list[dict[str, Any]]:
    """Merges several rankings of (possibly overlapping) rows by id using
    RRF: score(doc) = sum over lists containing doc of 1 / (k + rank + 1).
    Returns rows (de-duplicated, first occurrence wins for the row payload)
    sorted by descending fused score."""
    scores: dict[UUID, float] = {}
    rows_by_id: dict[UUID, dict[str, Any]] = {}
    for ranked in ranked_lists:
        for rank, row in enumerate(ranked):
            row_id = row["id"]
            scores[row_id] = scores.get(row_id, 0.0) + 1.0 / (k + rank + 1)
            rows_by_id.setdefault(row_id, row)
    ordered_ids = sorted(scores, key=lambda i: scores[i], reverse=True)
    return [rows_by_id[i] for i in ordered_ids]


def _row_to_evidence(row: dict[str, Any]) -> Evidence:
    snippet = row.get("summary") or row.get("title") or ""
    return Evidence(
        source=row["source_name"],
        url=row.get("url"),
        snippet=snippet,
        supports=None,  # the fact_check node decides; never set at search time
        retrieved_at=datetime.now(UTC),
    )


class ReferenceEvidenceSearch:
    """Satisfies `contracts.interfaces.EvidenceSearch`.

    Reads only `reference_articles` (fact-checkers and official sources,
    Phase A2) — never fetches a live web page. `embedder` is injected so the
    composition root (`worker.tasks.verify`) decides `EMBEDDER=fake`
    (tests/CI) vs `bge-m3` (real), the same pattern `enrichment.enricher.
    build_embedder` already establishes; this module never imports a heavy ML
    library itself.
    """

    def __init__(
        self,
        embedder: Embedder,
        *,
        database_url: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._embedder = embedder
        self._database_url = database_url
        self._settings = settings or get_settings()

    def _sessionmaker(self) -> tuple[Any, async_sessionmaker[AsyncSession]]:
        return create_scoped_sessionmaker(self._database_url)

    async def search(self, query: str, *, max_results: int = 5) -> list[Evidence]:
        query = query.strip()
        if not query:
            return []
        embedding = await self._embedder.embed(query)

        engine, sessionmaker = self._sessionmaker()
        try:
            async with sessionmaker() as session:
                fts_rows = await _fts_search(
                    session, query, self._settings.evidence_fts_candidates
                )
                vector_rows = await _vector_search(
                    session, embedding, self._settings.evidence_vector_candidates
                )
        finally:
            await engine.dispose()

        merged = _reciprocal_rank_fusion(
            [fts_rows, vector_rows], k=self._settings.evidence_rrf_k
        )
        return [_row_to_evidence(row) for row in merged[:max_results]]


def _protocol_check(embedder: Embedder) -> EvidenceSearch:
    """Structural-typing proof this satisfies `EvidenceSearch`, same
    convention as every `contracts.fakes.*` module's `_: Protocol = Impl()`."""
    return ReferenceEvidenceSearch(embedder)
