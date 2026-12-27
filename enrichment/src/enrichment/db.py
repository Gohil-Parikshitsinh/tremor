"""Own async engine/session for the enrichment package.

Deliberately does not import `api.db.session` or any `api` ORM model: this
package (and `worker`, which depends on it) must stay independent of `api` —
see docs/CONTRACTS.md's "which phase implements what" and docs/ENRICHMENT.md.
All reads/writes against `raw_items`, `enrichments` and `gazetteer` go through
plain SQLAlchemy Core (`sqlalchemy.text`), not an ORM mapping.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from enrichment.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _sessionmaker


async def get_session() -> AsyncGenerator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def reset_engine_for_tests() -> None:
    """Dispose the cached engine so tests can rebind to a fresh event loop."""
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


def create_scoped_sessionmaker(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """A fresh engine + sessionmaker, independent of the cached singleton.

    Celery tasks (`worker/src/worker/tasks/enrich.py`) each run inside their
    own `asyncio.run()` call — a brand new event loop every invocation. An
    asyncpg connection pool is bound to the loop it was first used from, so
    reusing the cached module-level engine (`get_engine()`) across separate
    `asyncio.run()` calls would hand a later call a pooled connection tied to
    an already-closed loop (the exact failure mode docs/DECISIONS.md P0-009
    describes for a shared test session, here across task invocations
    instead). Each task creates one of these, uses it, and disposes it
    before returning.
    """
    url = database_url or get_settings().database_url
    engine = create_async_engine(url, pool_pre_ping=True)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    return engine, sessionmaker
