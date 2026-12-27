import asyncio
import os
from logging.config import fileConfig

from alembic import context

# Import the ORM models so Base.metadata is fully populated for autogenerate.
from api.models import Base
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

owner_database_url = os.environ.get("OWNER_DATABASE_URL")
if owner_database_url:
    config.set_main_option("sqlalchemy.url", owner_database_url)

target_metadata = Base.metadata

# PostGIS/topology create these themselves; autogenerate must never propose
# dropping them just because they are not in our own metadata.
_EXTENSION_OWNED_TABLES = {"spatial_ref_sys", "layer", "topology"}


def include_object(object: object, name: str | None, type_: str, *_args: object) -> bool:
    return not (type_ == "table" and name in _EXTENSION_OWNED_TABLES)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
