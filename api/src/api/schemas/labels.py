from __future__ import annotations

from datetime import datetime
from uuid import UUID

from contracts.models import Language, SourceType
from pydantic import BaseModel


class LabelItem(BaseModel):
    """`RawItem` plus `source_type`, returned only by `GET /v1/labels/next`.

    The labelling screen needs to display an item's source type, but
    `contracts.models.RawItem` intentionally only carries `source_id` (see
    `docs/CONTRACTS.md`'s "known gaps" note, which says to add query params
    rather than change what `RawItem` means). This is a new response type for
    a new, Phase-D-only endpoint — it doesn't change `RawItem` or any
    endpoint another phase depends on (`GET /v1/items` still returns plain
    `RawItem`s).

    Deliberately has no `author_handle_hash` field: the labelling screen must
    never show or receive anything author-related, not even a salted hash, so
    it's left off the wire rather than merely left out of the UI.
    """

    id: UUID
    source_id: UUID
    source_type: SourceType
    external_id: str
    url: str | None = None
    text: str
    language: Language
    published_at: datetime
    collected_at: datetime


class LabelCounts(BaseModel):
    rumour: int = 0
    tension: int = 0
    normal: int = 0


class ProgressResponse(BaseModel):
    """Response for `GET /v1/labels/progress`.

    `total` is the size of the scope being tracked (the sample's item count
    when `sample` is given, otherwise the total number of raw items).
    `labelled`/`remaining` count distinct items with at least one label from
    `labeller` (or from anyone, when `labeller` is omitted) within that scope.
    `sample_remaining` is `None` when no `sample` was given.
    """

    scope: int
    labelled: int
    remaining: int
    by_label: LabelCounts
    by_language: dict[str, int]
    by_source_type: dict[str, int]
    sample: str | None
    sample_total: int | None
    sample_remaining: int | None


class LabelExportRow(BaseModel):
    """One row of `GET /v1/labels/export`. Deliberately has no author field."""

    item_id: str
    text: str
    language: str
    source_type: str
    label: str
    severity: str | None
    labeller: str
    notes: str | None
    created_at: str
    stratum: str | None
