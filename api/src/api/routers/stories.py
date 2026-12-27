from __future__ import annotations

from uuid import UUID

from contracts.models import Signal, Story
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.db.session import get_session
from api.schemas.common import Page
from api.schemas.stories import StoryItemOut
from api.services import stories as stories_service

router = APIRouter(prefix="/v1/stories", tags=["stories"])


@router.get("")
async def list_stories(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[Story]:
    items, total = await stories_service.list_stories(session, limit=limit, offset=offset)
    return Page[Story](items=items, total=total, limit=limit, offset=offset)


@router.get("/{story_id}")
async def get_story(story_id: UUID, session: AsyncSession = Depends(get_session)) -> Story:
    story = await stories_service.get_story(session, story_id)
    if story is None:
        raise HTTPException(status_code=404, detail="story not found")
    return story


# Phase C additions: a story's member items and signals (nothing returned
# either today per docs/CONTRACTS.md's "Known gaps").
@router.get("/{story_id}/items")
async def list_story_items(
    story_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[StoryItemOut]:
    story = await stories_service.get_story(session, story_id)
    if story is None:
        raise HTTPException(status_code=404, detail="story not found")
    items, total = await stories_service.list_story_items(
        session, story_id, limit=limit, offset=offset
    )
    return Page[StoryItemOut](items=items, total=total, limit=limit, offset=offset)


@router.get("/{story_id}/signals")
async def list_story_signals(
    story_id: UUID, session: AsyncSession = Depends(get_session)
) -> list[Signal]:
    story = await stories_service.get_story(session, story_id)
    if story is None:
        raise HTTPException(status_code=404, detail="story not found")
    return await stories_service.list_story_signals(session, story_id)
