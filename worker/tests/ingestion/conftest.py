from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from worker.ingestion import store


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    async with store.session_scope() as session:
        yield session


@pytest.fixture
def test_salt() -> str:
    return "worker-ingestion-tests-salt"


@pytest.fixture(autouse=True)
async def _cleanup_test_sources() -> AsyncGenerator[None]:
    """Removes any `sources`/`raw_items` rows this test file's names create.

    Every ingestion test that writes to the real Postgres names its sources
    with the `Phase A test: ` prefix so this fixture can find and remove them
    afterwards without touching rows any other suite (or another Wave 1
    phase's own testing against the same database) created.
    """
    yield
    async with store.session_scope() as session:
        rows = (
            await session.execute(
                sa.select(store.sources_table.c.id).where(
                    store.sources_table.c.name.like("Phase A test:%")
                )
            )
        ).scalars()
        ids = list(rows)
        if ids:
            await session.execute(
                sa.delete(store.raw_items_table).where(
                    store.raw_items_table.c.source_id.in_(ids)
                )
            )
            await session.execute(
                sa.delete(store.sources_table).where(store.sources_table.c.id.in_(ids))
            )
            await session.commit()
