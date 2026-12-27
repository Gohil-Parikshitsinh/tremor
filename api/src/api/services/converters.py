"""ORM row -> `contracts` Pydantic model conversions.

Keeping these in one place means a router never has to know whether a field
comes straight off the row or needs reshaping (e.g. a PostGIS point -> a plain
(lon, lat) tuple).
"""

from __future__ import annotations

from contracts.models import AgentStep, Alert, Evidence, Label, RawItem, Story
from geoalchemy2.shape import to_shape

from api.models import alert as alert_orm
from api.models import label as label_orm
from api.models import raw_item as raw_item_orm
from api.models import story as story_orm


def raw_item_to_model(row: raw_item_orm.RawItem) -> RawItem:
    return RawItem(
        id=row.id,
        source_id=row.source_id,
        external_id=row.external_id,
        url=row.url,
        author_handle_hash=row.author_handle_hash,
        text=row.text,
        language=row.language,  # type: ignore[arg-type]
        published_at=row.published_at,
        collected_at=row.collected_at,
        content_hash=row.content_hash,
    )


def story_to_model(row: story_orm.Story) -> Story:
    area: tuple[float, float] | None = None
    if row.area is not None:
        point = to_shape(row.area)
        area = (point.x, point.y)
    return Story(
        id=row.id,
        title=row.title,
        summary=row.summary,
        centroid=list(row.centroid),
        area=area,
        district=row.district,
        first_seen=row.first_seen,
        last_seen=row.last_seen,
        item_count=row.item_count,
    )


def alert_to_model(row: alert_orm.Alert) -> Alert:
    return Alert(
        id=row.id,
        story_id=row.story_id,
        risk_score=row.risk_score,
        severity=row.severity,  # type: ignore[arg-type]
        category=row.category,  # type: ignore[arg-type]
        status=row.status,  # type: ignore[arg-type]
        reasoning=[AgentStep.model_validate(step) for step in row.reasoning],
        evidence=[Evidence.model_validate(item) for item in row.evidence],
        created_at=row.created_at,
        reviewed_by=row.reviewed_by,
        reviewed_at=row.reviewed_at,
    )


def label_to_model(row: label_orm.Label) -> Label:
    return Label(
        id=row.id,
        item_id=row.item_id,
        label=row.label,  # type: ignore[arg-type]
        severity=row.severity,  # type: ignore[arg-type]
        labeller=row.labeller,
        notes=row.notes,
        created_at=row.created_at,
    )
