"""Phase A2: fact-checker / official-source reference articles.

Evidence for the future verification agents (`EvidenceSearch`), never content
for story/signal detection: rows here are written directly by
`ReferenceFeedConnector` (`worker/src/worker/ingestion/connectors/reference.py`)
and are never inserted into `raw_items`, never enriched, never clustered, and
never sampled for labelling. See docs/CONTRACTS.md and docs/INGESTION.md.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from contracts.models import EMBEDDING_DIM
from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import language_enum


class ReferenceArticle(Base):
    __tablename__ = "reference_articles"
    __table_args__ = (
        # `simple` config (no stemming) so Hindi/Gujarati text is tokenised on
        # whitespace rather than run through English-specific stemming rules.
        # Written in the exact form Postgres normalises the expression to
        # (explicit `::regconfig`/`::text` casts) so `alembic check` doesn't
        # see a cosmetic diff between this declaration and the live index.
        sa.Index(
            "ix_reference_articles_title_summary_fts",
            sa.text(
                "to_tsvector('simple'::regconfig, (COALESCE(title, ''::text) || "
                "' '::text) || COALESCE(summary, ''::text))"
            ),
            postgresql_using="gin",
        ),
        # --- Phase F: verification agents ---
        sa.Index(
            "ix_reference_articles_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        # --- end Phase F ---
    )

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(sa.Text, nullable=False)
    title: Mapped[str] = mapped_column(sa.Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(sa.Text)
    language: Mapped[str | None] = mapped_column(language_enum)
    published_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    collected_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    content_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False, unique=True)
    claims: Mapped[list[str]] = mapped_column(sa.ARRAY(sa.Text), nullable=False, default=list)
    # --- Phase F: verification agents ---
    # Backfilled asynchronously by worker.tasks.embed_references_backfill
    # (Phase B's embedder); null until then. Used by agents.evidence
    # .ReferenceEvidenceSearch for the vector side of its hybrid search
    # (cross-language matching: claims in Hindi/Gujarati against English
    # fact-checks). See docs/AGENTS.md.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    # --- end Phase F ---
