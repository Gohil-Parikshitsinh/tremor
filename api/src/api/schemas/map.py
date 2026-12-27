from __future__ import annotations

from uuid import UUID

from contracts.models import AlertCategory, Severity
from pydantic import BaseModel


class Hotspot(BaseModel):
    story_id: UUID
    title: str
    lon: float
    lat: float
    district: str | None
    item_count: int
    risk_score: float | None
    severity: Severity | None
    category: AlertCategory | None
