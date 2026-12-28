from collections.abc import AsyncIterator, Callable

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from recruiter_ai.infra.settings import Settings


def create_engine(settings: Settings, *, null_pool: bool = False) -> AsyncEngine:
    # hide_parameters: a failed write must not put what it was writing into the
    # error text, and from there into the logs (F25).
    kwargs: dict[str, object] = {"pool_pre_ping": True, "echo": False, "hide_parameters": True}
    if null_pool:
        kwargs["poolclass"] = NullPool
    return create_async_engine(settings.database_url, **kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


def session_dependency(
    factory: async_sessionmaker[AsyncSession],
) -> Callable[[], AsyncIterator[AsyncSession]]:
    async def get_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    return get_session
