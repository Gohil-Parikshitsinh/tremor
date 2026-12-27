from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from contracts.models import EMBEDDING_DIM
from geoalchemy2 import Geography
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base


class Enrichment(Base):
    __tablename__ = "enrichments"
    # `location`'s GiST index is created automatically by geoalchemy2's Geography
    # type (as `idx_enrichments_location`); only the HNSW index needs declaring here.
    __table_args__ = (
        sa.Index(
            "ix_enrichments_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("raw_items.id", ondelete="CASCADE"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    places: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    location: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326), nullable=True
    )
    entities: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    inflammatory_score: Mapped[float] = mapped_column(sa.Float, nullable=False)
    toxicity_score: Mapped[float] = mapped_column(sa.Float, nullable=False)
    model_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
