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
from api.models import source as source_orm
from api.models import story as story_orm
from api.schemas.alerts import AlertListItem
from api.schemas.stories import StoryItemOut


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


def story_item_to_model(
    item_row: raw_item_orm.RawItem, source_row: source_orm.Source
) -> StoryItemOut:
    """Phase C: a story's member `RawItem`, with its source's type/name attached.

    Never includes an author identity — `author_handle_hash` is deliberately
    left out of `StoryItemOut`.
    """
    return StoryItemOut(
        id=item_row.id,
        source_id=item_row.source_id,
        source_type=source_row.type,  # type: ignore[arg-type]
        source_name=source_row.name,
        external_id=item_row.external_id,
        url=item_row.url,
        text=item_row.text,
        language=item_row.language,  # type: ignore[arg-type]
        published_at=item_row.published_at,
        collected_at=item_row.collected_at,
    )


def alert_to_list_item(alert_row: alert_orm.Alert, story_row: story_orm.Story) -> AlertListItem:
    """Phase C: an `Alert` plus the story context the queue table needs."""
    story_area: tuple[float, float] | None = None
    if story_row.area is not None:
        point = to_shape(story_row.area)
        story_area = (point.x, point.y)
    return AlertListItem(
        id=alert_row.id,
        story_id=alert_row.story_id,
        risk_score=alert_row.risk_score,
        severity=alert_row.severity,  # type: ignore[arg-type]
        category=alert_row.category,  # type: ignore[arg-type]
        status=alert_row.status,  # type: ignore[arg-type]
        reasoning=[AgentStep.model_validate(step) for step in alert_row.reasoning],
        evidence=[Evidence.model_validate(item) for item in alert_row.evidence],
        created_at=alert_row.created_at,
        reviewed_by=alert_row.reviewed_by,
        reviewed_at=alert_row.reviewed_at,
        story_title=story_row.title,
        story_district=story_row.district,
        story_area=story_area,
        story_item_count=story_row.item_count,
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
