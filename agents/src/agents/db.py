"""Own async engine/session for the `agents` package.

Deliberately does not import `api.db.session` or any `api` ORM model — same
reasoning as `enrichment.db`/`detection`'s own engines (see docs/CONTRACTS.md
"which phase implements what" and `docs/DECISIONS.md` PB-008): `agents` reads
`reference_articles` via plain SQLAlchemy Core (`sqlalchemy.text`), never an
ORM mapping, so it stays independent of `api`.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from agents.config import get_settings


def create_scoped_sessionmaker(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """A fresh engine + sessionmaker, independent of any cached singleton.

    Same reasoning as `enrichment.db.create_scoped_sessionmaker`: a Celery
    task (`worker.tasks.verify`) runs inside its own `asyncio.run()` call —
    a brand new event loop every invocation — and an asyncpg connection pool
    is bound to the loop it was first used from. Each call creates one of
    these, uses it, and disposes it before returning.
    """
    url = database_url or get_settings().database_url
    engine = create_async_engine(url, pool_pre_ping=True)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    return engine, sessionmaker
