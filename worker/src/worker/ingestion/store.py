"""Ingestion's own database access: upserts `sources`, inserts `raw_items`.

Deliberately written with SQLAlchemy Core against hand-declared `Table`
objects (not the `api` package's ORM models): Phase A must not import from
`api/` (owned by Phase 0/other phases), and this keeps worker's ingestion
code fully self-contained. The column set matches
`api/migrations/versions/892e6ea62868_initial_schema.py` plus the four
columns this phase's own migration adds to `sources`
(see `api/migrations/versions/*_sources_ingestion_state.py`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from contracts.models import RawItem, SourceType
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from worker.config import get_settings

metadata = sa.MetaData()

source_type_enum = sa.Enum(
    # --- Phase A2 ---: "gdelt"/"bluesky" added by this phase's migration.
    "rss", "reddit", "youtube", "telegram", "gdelt", "bluesky",
    name="source_type", create_type=False,
)
language_enum = sa.Enum("en", "hi", "gu", "hinglish", name="language", create_type=False)

sources_table = sa.Table(
    "sources",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("type", source_type_enum, nullable=False),
    sa.Column("name", sa.String(200), nullable=False),
    sa.Column("url", sa.Text),
    sa.Column("handle", sa.String(200)),
    sa.Column("language_hint", language_enum),
    sa.Column("active", sa.Boolean, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True)),
    # Added by this phase's migration:
    sa.Column("config", JSONB, nullable=False),
    sa.Column("last_fetched_at", sa.DateTime(timezone=True)),
    sa.Column("last_error", sa.Text),
    sa.Column("fetch_count", sa.BigInteger, nullable=False),
)

raw_items_table = sa.Table(
    "raw_items",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("source_id", sa.Uuid, nullable=False),
    sa.Column("external_id", sa.String(300), nullable=False),
    sa.Column("url", sa.Text),
    sa.Column("author_handle_hash", sa.String(128)),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("language", language_enum, nullable=False),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("content_hash", sa.String(64), nullable=False),
)

# --- Phase A2 --- `reference_articles`: fact-checker/official-source feeds
# (`ReferenceFeedConnector`). Evidence for the future verification agents,
# never content for story/signal detection: never read by `raw_items`-based
# code, never enriched. See api/migrations/versions/1b51caa0b1be_*.py and
# api/src/api/models/reference_article.py (the authoritative schema; this
# Core `Table` mirrors it so `worker` never imports from `api/`, matching
# the rest of this file — see its own module docstring).
reference_articles_table = sa.Table(
    "reference_articles",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("source_id", sa.Uuid, nullable=False),
    sa.Column("url", sa.Text, nullable=False),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("summary", sa.Text),
    sa.Column("language", language_enum),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("content_hash", sa.String(64), nullable=False),
    sa.Column("claims", sa.ARRAY(sa.Text), nullable=False),
)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """One `AsyncSession`, backed by a fresh engine disposed on exit.

    Deliberately *not* a cached module-level engine: each Celery task
    invocation runs its own `asyncio.run(...)` (a fresh event loop every time),
    and an asyncpg connection pool bound to one loop breaks on the next
    (`RuntimeError: ... attached to a different loop`) if reused across calls
    — see docs/DECISIONS.md PA-001. Creating and disposing an engine per call
    costs one extra connection setup per task, which is fine at
    `INGEST_INTERVAL_MINUTES` cadence.
    """
    engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessionmaker() as session:
            yield session
    finally:
        await engine.dispose()


def source_id_for(source_type: str, name: str) -> UUID:
    """Deterministic id for a source, keyed by (type, name).

    Lets `sources-sync`/the FixtureConnector re-run against an unchanged
    config/fixture file as a no-op (upsert by id), matching the pattern
    `contracts.fakes.FakeConnector` and `api/scripts/seed.py` already use.
    """
    return uuid5(NAMESPACE_URL, f"tremor:source:{source_type}:{name}")


async def upsert_source(
    session: AsyncSession,
    *,
    source_type: SourceType,
    name: str,
    url: str | None = None,
    handle: str | None = None,
    language_hint: str | None = None,
    config: dict[str, Any] | None = None,
    active: bool = True,
) -> UUID:
    """Create or update a source by its deterministic (type, name) id.

    Never overwrites `config`'s mutable fetch-state keys (e.g. a connector's
    ETag) with a stale value from `config/sources.yaml`: merges the new static
    config on top of whatever's already stored instead of replacing it.
    """
    source_id = source_id_for(source_type, name)
    new_config = dict(config or {})

    existing = (
        await session.execute(
            sa.select(sources_table.c.config).where(sources_table.c.id == source_id)
        )
    ).scalar_one_or_none()
    merged_config = {**(existing or {}), **new_config} if existing is not None else new_config

    stmt = (
        pg_insert(sources_table)
        .values(
            id=source_id,
            type=source_type,
            name=name,
            url=url,
            handle=handle,
            language_hint=language_hint,
            active=active,
            config=merged_config,
            fetch_count=0,
        )
        .on_conflict_do_update(
            index_elements=["id"],
            set_={
                "url": url,
                "handle": handle,
                "language_hint": language_hint,
                "active": active,
                "config": merged_config,
            },
        )
    )
    await session.execute(stmt)
    return source_id


async def list_active_sources(session: AsyncSession) -> list[sa.Row[Any]]:
    stmt = sa.select(sources_table).where(sources_table.c.active.is_(True))
    return list((await session.execute(stmt)).all())


async def get_source(session: AsyncSession, source_id: UUID) -> sa.Row[Any] | None:
    stmt = sa.select(sources_table).where(sources_table.c.id == source_id)
    return (await session.execute(stmt)).first()


async def update_source_fetch_state(
    session: AsyncSession,
    source_id: UUID,
    *,
    last_fetched_at: datetime | None = None,
    last_error: str | None = "",
    config: dict[str, Any] | None = None,
) -> None:
    """Record the outcome of one fetch cycle for a source.

    `last_error`: pass a message on failure, `None` to explicitly clear it on
    success, or the default `""` to leave it untouched (distinct from `None`,
    since a successful run should normally clear a previous error).
    """
    values: dict[str, Any] = {"fetch_count": sources_table.c.fetch_count + 1}
    if last_fetched_at is not None:
        values["last_fetched_at"] = last_fetched_at
    if last_error != "":
        values["last_error"] = last_error
    if config is not None:
        values["config"] = config
    stmt = sa.update(sources_table).where(sources_table.c.id == source_id).values(**values)
    await session.execute(stmt)


async def insert_raw_items(session: AsyncSession, items: list[RawItem]) -> list[UUID]:
    """Insert new raw items; returns only the ids that were actually inserted.

    Every `RawItem.id` is a fresh `uuid4` (see `ingestion/build.py`), so
    de-duplication relies entirely on the table's own unique constraints:
    `content_hash` (the final guard against the same text appearing twice,
    possibly under a different source/external_id) and
    `(source_id, external_id)`. A bare `ON CONFLICT DO NOTHING` (no named
    arbiter) suppresses a conflict on *either* constraint, so one connector
    batch can never crash the ingest cycle on a duplicate, whichever
    constraint it happens to hit.
    """
    if not items:
        return []
    # De-duplicate within the batch itself first (e.g. overlapping pagination
    # pages): keep the first occurrence of each content_hash.
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for item in items:
        if item.content_hash in seen:
            continue
        seen.add(item.content_hash)
        rows.append(
            {
                "id": item.id,
                "source_id": item.source_id,
                "external_id": item.external_id,
                "url": item.url,
                "author_handle_hash": item.author_handle_hash,
                "text": item.text,
                "language": item.language,
                "published_at": item.published_at,
                "collected_at": item.collected_at,
                "content_hash": item.content_hash,
            }
        )

    stmt = (
        pg_insert(raw_items_table)
        .values(rows)
        .on_conflict_do_nothing()
        .returning(raw_items_table.c.id)
    )
    return [row[0] for row in (await session.execute(stmt)).all()]


@dataclass(frozen=True)
class ReferenceArticleRecord:
    """One row to write to `reference_articles` (not a `contracts` model: see
    docs/DECISIONS.md PA2-001 — this phase's only contract change is the two
    new `SourceType` values, so fact-checker/official-source articles get a
    plain, worker-local shape instead of a new shared model)."""

    id: UUID
    source_id: UUID
    url: str
    title: str
    summary: str | None
    language: str | None
    published_at: datetime
    collected_at: datetime
    content_hash: str
    claims: list[str]


async def insert_reference_articles(
    session: AsyncSession, items: list[ReferenceArticleRecord]
) -> list[UUID]:
    """Insert new reference articles; returns only the ids actually inserted.

    Mirrors `insert_raw_items`'s de-dup approach (bare `ON CONFLICT DO
    NOTHING` against `content_hash`'s own UNIQUE constraint), but writes to
    `reference_articles`, never `raw_items` — these rows are evidence for the
    future verification agents, not content for story/signal detection.
    """
    if not items:
        return []
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for item in items:
        if item.content_hash in seen:
            continue
        seen.add(item.content_hash)
        rows.append(
            {
                "id": item.id,
                "source_id": item.source_id,
                "url": item.url,
                "title": item.title,
                "summary": item.summary,
                "language": item.language,
                "published_at": item.published_at,
                "collected_at": item.collected_at,
                "content_hash": item.content_hash,
                "claims": item.claims,
            }
        )

    stmt = (
        pg_insert(reference_articles_table)
        .values(rows)
        .on_conflict_do_nothing()
        .returning(reference_articles_table.c.id)
    )
    return [row[0] for row in (await session.execute(stmt)).all()]


def utcnow() -> datetime:
    return datetime.now(UTC)
