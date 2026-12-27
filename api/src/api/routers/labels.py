from __future__ import annotations

from contracts.models import Label, RawItem
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.requests import LabelCreateRequest
from api.services import labels as labels_service

router = APIRouter(prefix="/v1/labels", tags=["labels"])


@router.post("", status_code=201)
async def create_label(
    payload: LabelCreateRequest, session: AsyncSession = Depends(get_session)
) -> Label:
    return await labels_service.create_label(session, payload)


@router.get("/next")
async def next_unlabelled_item(session: AsyncSession = Depends(get_session)) -> RawItem:
    item = await labels_service.next_unlabelled_item(session)
    if item is None:
        raise HTTPException(status_code=404, detail="no unlabelled items remaining")
    return item
