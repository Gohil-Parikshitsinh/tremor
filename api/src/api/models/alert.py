from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import alert_category_enum, alert_status_enum, severity_enum


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    story_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("stories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    risk_score: Mapped[float] = mapped_column(sa.Float, nullable=False)
    severity: Mapped[str] = mapped_column(severity_enum, nullable=False, index=True)
    category: Mapped[str] = mapped_column(alert_category_enum, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        alert_status_enum, nullable=False, default="pending", index=True
    )
    reasoning: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    evidence: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(), index=True
    )
    reviewed_by: Mapped[str | None] = mapped_column(sa.String(200))
    reviewed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
