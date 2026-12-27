from __future__ import annotations

from typing import Literal
from uuid import UUID

from contracts.models import LabelValue, Severity
from pydantic import BaseModel, Field


class AlertReviewRequest(BaseModel):
    action: Literal["approve", "dismiss"]
    reviewed_by: str = Field(min_length=1)
    # Phase C addition: optional analyst note, written to the audit log alongside
    # the review. Additive — existing callers that omit `note` keep working.
    note: str | None = Field(default=None, max_length=500)


class LabelCreateRequest(BaseModel):
    item_id: UUID
    label: LabelValue
    severity: Severity | None = None
    labeller: str
    notes: str | None = None
