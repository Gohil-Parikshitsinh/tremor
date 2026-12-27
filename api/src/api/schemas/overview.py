"""Phase C: API-only response schema for GET /v1/overview."""

from __future__ import annotations

from pydantic import BaseModel


class DistrictPendingCount(BaseModel):
    district: str
    pending_count: int


class OverviewResponse(BaseModel):
    alerts_by_status: dict[str, int]
    alerts_by_severity: dict[str, int]
    stories_active_24h: int
    items_collected_24h: int
    top_districts: list[DistrictPendingCount]
