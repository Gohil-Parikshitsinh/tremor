"""Phase C: API-only response schemas for the alert queue.

`AlertListItem` is additive over `contracts.models.Alert` (same precedent as
`Hotspot`/`StoryItemOut`): it carries every `Alert` field plus the story
context the dashboard's queue table needs in one request, avoiding an N+1
call to `GET /v1/stories/{id}` per row.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from contracts.models import AgentStep, AlertCategory, AlertStatus, Evidence, Severity
from pydantic import BaseModel


class AlertListItem(BaseModel):
    id: UUID
    story_id: UUID
    risk_score: float
    severity: Severity
    category: AlertCategory
    status: AlertStatus
    reasoning: list[AgentStep]
    evidence: list[Evidence]
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    story_title: str
    story_district: str | None
    story_area: tuple[float, float] | None
    story_item_count: int
