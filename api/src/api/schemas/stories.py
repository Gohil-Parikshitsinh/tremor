"""Phase C: API-only response schemas for story detail sub-resources."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from contracts.models import Language, SourceType
from pydantic import BaseModel


class StoryItemOut(BaseModel):
    """A `RawItem` belonging to a story, additionally carrying its source's
    type and name so the story-detail items timeline can render "source type"
    (per `docs/CONTRACTS.md`'s brief) without an N+1 lookup per item. Never
    includes an author identity.
    """

    id: UUID
    source_id: UUID
    source_type: SourceType
    source_name: str
    external_id: str
    url: str | None
    text: str
    language: Language
    published_at: datetime
    collected_at: datetime
