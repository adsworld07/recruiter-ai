from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from recruiter_ai.domain.models import Base
from recruiter_ai.infra.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        for name in REQUIRED_EXTENSIONS:
            context.execute(f'CREATE EXTENSION IF NOT EXISTS "{name}"')
        context.run_migrations()


# G-20A: extensions the schema needs. The migration chain creates `citext`
# but never `vector` (used from revision 1514ba65a3d7), so a fresh database
# could not be migrated without an out-of-band step. They are ensured here,
# before any migration runs, instead of editing historical migrations.
REQUIRED_EXTENSIONS = ("citext", "vector")


def ensure_required_extensions(connection: Connection) -> None:
    from sqlalchemy import text

    installed = {
        row[0]
        for row in connection.execute(
            text("SELECT extname FROM pg_extension WHERE extname = ANY(:names)"),
            {"names": list(REQUIRED_EXTENSIONS)},
        )
    }
    for name in REQUIRED_EXTENSIONS:
        if name in installed:
            continue
        try:
            with connection.begin_nested():
                connection.execute(text(f'CREATE EXTENSION IF NOT EXISTS "{name}"'))
        except Exception as exc:
            raise RuntimeError(
                f'The PostgreSQL extension "{name}" is not installed and this database user cannot '
                f'create it. Ask a database administrator to run: CREATE EXTENSION IF NOT EXISTS "{name}"; '
                "then rerun the migrations. (On Amazon RDS the master user can create it; pgvector "
                "must be available on the server.)"
            ) from exc


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        ensure_required_extensions(connection)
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
    import asyncio

    asyncio.run(run_migrations_online())
