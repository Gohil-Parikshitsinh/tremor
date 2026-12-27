from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from geoalchemy2 import Geography
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base
from api.models._enums import place_kind_enum


class GazetteerEntry(Base):
    __tablename__ = "gazetteer"
    # `location`'s GiST index is created automatically by geoalchemy2's Geography
    # type (as `idx_gazetteer_location`); only the trigram index needs declaring here.
    __table_args__ = (
        sa.Index(
            "ix_gazetteer_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    name_hi: Mapped[str | None] = mapped_column(sa.String(200))
    name_gu: Mapped[str | None] = mapped_column(sa.String(200))
    aliases: Mapped[list[str]] = mapped_column(sa.ARRAY(sa.Text), nullable=False, default=list)
    kind: Mapped[str] = mapped_column(place_kind_enum, nullable=False)
    district: Mapped[str | None] = mapped_column(sa.String(120), index=True)
    location: Mapped[Any] = mapped_column(
        Geography(geometry_type="POINT", srid=4326), nullable=False
    )
