from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException
from redis.asyncio import Redis

from api.core.config import get_settings
from api.db.session import get_engine

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready() -> dict[str, str]:
    settings = get_settings()
    errors: list[str] = []

    try:
        engine = get_engine()
        async with engine.connect() as connection:
            await connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - reported to the caller, not swallowed
        errors.append(f"database: {exc}")

    try:
        redis = Redis.from_url(settings.redis_url)
        try:
            await redis.ping()
        finally:
            await redis.aclose()
    except Exception as exc:  # noqa: BLE001 - reported to the caller, not swallowed
        errors.append(f"redis: {exc}")

    if errors:
        raise HTTPException(status_code=503, detail=errors)
    return {"status": "ready"}
