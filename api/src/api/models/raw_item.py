from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import language_enum


class RawItem(Base):
    __tablename__ = "raw_items"
    __table_args__ = (
        sa.UniqueConstraint("source_id", "external_id", name="uq_raw_items_source_external"),
    )

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(sa.String(300), nullable=False)
    url: Mapped[str | None] = mapped_column(sa.Text)
    author_handle_hash: Mapped[str | None] = mapped_column(sa.String(128))
    text: Mapped[str] = mapped_column(sa.Text, nullable=False)
    language: Mapped[str] = mapped_column(language_enum, nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    collected_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(), index=True
    )
    content_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False, unique=True)
