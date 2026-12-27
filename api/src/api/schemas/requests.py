from __future__ import annotations

from typing import Literal
from uuid import UUID

from contracts.models import LabelValue, Severity
from pydantic import BaseModel, ConfigDict, Field, model_validator


class AlertReviewRequest(BaseModel):
    action: Literal["approve", "dismiss"]
    reviewed_by: str = Field(min_length=1)
    # Phase C addition: optional analyst note, written to the audit log alongside
    # the review. Additive — existing callers that omit `note` keep working.
    note: str | None = Field(default=None, max_length=500)


class LabelCreateRequest(BaseModel):
    """Body of `POST /v1/labels`.

    Validation mirrors `docs/LABELLING_GUIDE.md`: `severity` is required for
    `rumour`/`tension` and must be absent for `normal`; `labeller` must be
    non-empty; `notes` is capped at 1000 chars (matches the `labels.notes`
    `Text` column, which has no DB-level length constraint, so this is an
    application-level guard against pasting something unbounded).
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    item_id: UUID
    label: LabelValue
    severity: Severity | None = None
    labeller: str = Field(min_length=1)
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _check_severity_matches_label(self) -> LabelCreateRequest:
        if self.label in ("rumour", "tension") and self.severity is None:
            raise ValueError(f"severity is required when label is {self.label!r}")
        if self.label == "normal" and self.severity is not None:
            raise ValueError("severity must be empty when label is 'normal'")
        return self
