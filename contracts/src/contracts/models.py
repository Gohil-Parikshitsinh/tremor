"""Shared Pydantic models for the Tremor pipeline.

Pipeline shape: RawItem -> EnrichedItem -> Story -> Signal -> AlertCandidate -> Alert.
These models are the contract every phase (A ingestion, B enrichment, C dashboard,
D labelling) builds against; changing a field here requires updating docs/CONTRACTS.md
and every affected test in the same commit.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SourceType = Literal["rss", "reddit", "youtube", "telegram", "gdelt", "bluesky"]
Language = Literal["en", "hi", "gu", "hinglish"]
PlaceKind = Literal["state", "district", "city", "town", "area"]
SignalType = Literal["spike", "fast_spread", "provocative_language", "new_claim"]
Severity = Literal["low", "medium", "high"]
AlertCategory = Literal["rumour", "tension"]
AlertStatus = Literal["pending", "approved", "dismissed"]
LabelValue = Literal["rumour", "tension", "normal"]

EMBEDDING_DIM = 1024


class TremorModel(BaseModel):
    """Base model: immutable-by-default-friendly config shared across the contract."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Source(TremorModel):
    id: UUID
    type: SourceType
    name: str
    url: str | None = None
    handle: str | None = None
    language_hint: Language | None = None
    active: bool = True
    created_at: datetime


class RawItem(TremorModel):
    """A single collected post/article, prior to any enrichment."""

    id: UUID
    source_id: UUID
    external_id: str
    url: str | None = None
    author_handle_hash: str | None = Field(
        default=None, description="Salted hash of the author handle; never the raw handle."
    )
    text: str
    language: Language
    published_at: datetime
    collected_at: datetime
    content_hash: str = Field(description="Hash used for de-duplication; unique per item.")


class Place(TremorModel):
    name: str
    kind: PlaceKind
    district: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class Entity(TremorModel):
    text: str
    type: str
    start: int | None = None
    end: int | None = None


class EnrichedItem(TremorModel):
    """One row of `enrichments`, keyed by the raw item it enriches."""

    item_id: UUID
    embedding: list[float] = Field(min_length=EMBEDDING_DIM, max_length=EMBEDDING_DIM)
    places: list[Place] = Field(default_factory=list)
    location: tuple[float, float] | None = Field(
        default=None, description="(lon, lat) of the best-guess location, WGS84."
    )
    entities: list[Entity] = Field(default_factory=list)
    inflammatory_score: float = Field(ge=0.0, le=1.0)
    toxicity_score: float = Field(ge=0.0, le=1.0)
    model_versions: dict[str, str] = Field(default_factory=dict)


class Story(TremorModel):
    id: UUID
    title: str
    summary: str
    centroid: list[float] = Field(min_length=EMBEDDING_DIM, max_length=EMBEDDING_DIM)
    area: tuple[float, float] | None = Field(default=None, description="(lon, lat) centroid.")
    district: str | None = None
    first_seen: datetime
    last_seen: datetime
    item_count: int = Field(ge=0)


class Signal(TremorModel):
    id: UUID
    story_id: UUID
    type: SignalType
    score: float = Field(ge=0.0)
    window_start: datetime
    window_end: datetime
    details: dict[str, object] = Field(default_factory=dict)


class Evidence(TremorModel):
    """A piece of supporting/contradicting material gathered for a claim."""

    source: str
    url: str | None = None
    snippet: str
    supports: bool | None = Field(
        default=None, description="True supports the claim, False contradicts, None unclear."
    )
    retrieved_at: datetime


class AgentStep(TremorModel):
    """One recorded step of a LangGraph agent's reasoning trace."""

    agent: str
    action: str
    input: dict[str, object] = Field(default_factory=dict)
    output: dict[str, object] = Field(default_factory=dict)
    timestamp: datetime


class AlertCandidate(TremorModel):
    """Produced by the verification agents, before human review turns it into an Alert."""

    story_id: UUID
    risk_score: float = Field(ge=0.0, le=1.0)
    severity: Severity
    category: AlertCategory
    reasoning: list[AgentStep] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class Alert(TremorModel):
    id: UUID
    story_id: UUID
    risk_score: float = Field(ge=0.0, le=1.0)
    severity: Severity
    category: AlertCategory
    status: AlertStatus = "pending"
    reasoning: list[AgentStep] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    created_at: datetime
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None


class Label(TremorModel):
    id: UUID
    item_id: UUID
    label: LabelValue
    severity: Severity | None = None
    labeller: str
    notes: str | None = None
    created_at: datetime


class GazetteerEntry(TremorModel):
    id: UUID
    name: str
    name_hi: str | None = None
    name_gu: str | None = None
    aliases: list[str] = Field(default_factory=list)
    kind: PlaceKind
    district: str | None = None
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
