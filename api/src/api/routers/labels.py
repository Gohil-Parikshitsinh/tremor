from __future__ import annotations

from uuid import UUID

from contracts.models import Label, Language, SourceType
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from api.db.session import get_session
from api.schemas.labels import LabelItem, ProgressResponse
from api.schemas.requests import LabelCreateRequest
from api.services import labels as labels_service

router = APIRouter(prefix="/v1/labels", tags=["labels"])


def _parse_exclude(exclude: str | None) -> list[UUID] | None:
    if not exclude:
        return None
    ids: list[UUID] = []
    for raw in exclude.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            ids.append(UUID(raw))
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail=f"invalid item id in exclude: {raw!r}"
            ) from exc
    return ids


@router.post("", status_code=201)
async def create_label(
    payload: LabelCreateRequest, session: AsyncSession = Depends(get_session)
) -> Label:
    return await labels_service.create_label(session, payload)


@router.get("/next")
async def next_unlabelled_item(
    labeller: str | None = None,
    sample: str | None = None,
    language: Language | None = None,
    source_type: SourceType | None = None,
    exclude: str | None = Query(
        default=None, description="comma-separated item ids to skip this session"
    ),
    session: AsyncSession = Depends(get_session),
) -> LabelItem:
    try:
        item = await labels_service.next_unlabelled_item(
            session,
            labeller=labeller,
            sample=sample,
            language=language,
            source_type=source_type,
            exclude=_parse_exclude(exclude),
        )
    except labels_service.SampleNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"sample {str(exc)!r} not found") from exc
    if item is None:
        raise HTTPException(status_code=404, detail="no unlabelled items remaining")
    return item


@router.get("/progress")
async def labels_progress(
    labeller: str | None = None,
    sample: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> ProgressResponse:
    try:
        return await labels_service.get_progress(session, labeller=labeller, sample=sample)
    except labels_service.SampleNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"sample {str(exc)!r} not found") from exc


@router.delete("/{label_id}", status_code=204)
async def delete_label(
    label_id: UUID,
    labeller: str,
    session: AsyncSession = Depends(get_session),
) -> Response:
    result = await labels_service.delete_label(session, label_id, labeller=labeller)
    if result == labels_service.DeleteResult.NOT_FOUND:
        raise HTTPException(status_code=404, detail="label not found")
    if result == labels_service.DeleteResult.FORBIDDEN:
        raise HTTPException(
            status_code=403, detail="only the labeller who created a label may delete it"
        )
    return Response(status_code=204)


@router.get("/export")
async def export_labels(
    format: str = Query("jsonl", pattern="^(jsonl|csv)$"),
    sample: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    try:
        # Reading the sample file (if any) up front turns a bad `sample` name
        # into a 404 before any streaming response has started.
        if sample is not None:
            labels_service.read_sample(sample)
    except labels_service.SampleNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"sample {str(exc)!r} not found") from exc

    if format == "csv":
        return StreamingResponse(
            labels_service.export_csv(session, sample=sample),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=labels-export.csv"},
        )
    return StreamingResponse(
        labels_service.export_jsonl(session, sample=sample),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": "attachment; filename=labels-export.jsonl"},
    )
