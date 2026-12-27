from __future__ import annotations

from typing import Literal
from uuid import UUID

from contracts.models import LabelValue, Severity
from pydantic import BaseModel


class AlertReviewRequest(BaseModel):
    action: Literal["approve", "dismiss"]
    reviewed_by: str


class LabelCreateRequest(BaseModel):
    item_id: UUID
    label: LabelValue
    severity: Severity | None = None
    labeller: str
    notes: str | None = None
