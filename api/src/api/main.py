from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.core.config import get_settings
from api.routers import alerts, health, items, labels, stories, ws
from api.routers import map as map_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(alerts.router)
    app.include_router(stories.router)
    app.include_router(items.router)
    app.include_router(labels.router)
    app.include_router(map_router.router)
    app.include_router(ws.router)

    return app


app = create_app()
