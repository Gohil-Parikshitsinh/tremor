from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from contracts.models import EMBEDDING_DIM
from geoalchemy2 import Geography
from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base


class Story(Base):
    __tablename__ = "stories"
    # `area`'s GiST index is created automatically by geoalchemy2's Geography
    # type (as `idx_stories_area`); only the HNSW index needs declaring here.
    __table_args__ = (
        sa.Index(
            "ix_stories_centroid_hnsw",
            "centroid",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"centroid": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(sa.Text, nullable=False)
    summary: Mapped[str] = mapped_column(sa.Text, nullable=False)
    centroid: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    area: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326), nullable=True
    )
    district: Mapped[str | None] = mapped_column(sa.String(120), index=True)
    first_seen: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    last_seen: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    item_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)


class StoryItem(Base):
    __tablename__ = "story_items"

    story_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("raw_items.id", ondelete="CASCADE"), primary_key=True
    )
