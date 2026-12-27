from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import language_enum, source_type_enum


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    type: Mapped[str] = mapped_column(source_type_enum, nullable=False)
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    url: Mapped[str | None] = mapped_column(sa.Text)
    handle: Mapped[str | None] = mapped_column(sa.String(200))
    language_hint: Mapped[str | None] = mapped_column(language_enum)
    active: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(), index=True
    )
