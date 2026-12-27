from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest
from enrichment.db import get_sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session
