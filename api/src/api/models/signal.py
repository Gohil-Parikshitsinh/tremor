from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import signal_type_enum


class Signal(Base):
    __tablename__ = "signals"
    # Added by Phase E's migration 423c66eaf4b3 ("signals idempotent
    # upsert"): `worker.tasks.detect_signals` re-runs detection for the same
    # story/window and must UPDATE, not duplicate, the existing row.
    __table_args__ = (
        sa.Index(
            "ux_signals_story_type_window_start",
            "story_id",
            "type",
            "window_start",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    story_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("stories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(signal_type_enum, nullable=False)
    score: Mapped[float] = mapped_column(sa.Float, nullable=False)
    window_start: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    window_end: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, index=True
    )
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
