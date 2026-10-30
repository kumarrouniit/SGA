from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from sga.config import Settings


class DatabaseConfigurationError(RuntimeError):
    pass


class DatabaseOperationError(RuntimeError):
    pass


class Database:
    def __init__(self, settings: Settings) -> None:
        self._engine: AsyncEngine | None = None
        self._sessions: async_sessionmaker[AsyncSession] | None = None
        if settings.database_url is None:
            return

        url = make_url(settings.database_url.get_secret_value())
        if url.drivername != "postgresql+psycopg":
            raise DatabaseConfigurationError(
                "SGA_DATABASE_URL must use the postgresql+psycopg driver"
            )
        timeout_ms = settings.database_statement_timeout_ms
        self._engine = create_async_engine(
            url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout_seconds,
            pool_recycle=1800,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={
                "connect_timeout": settings.database_connect_timeout_seconds,
                "options": f"-c statement_timeout={timeout_ms}",
            },
        )
        self._sessions = async_sessionmaker(
            self._engine,
            class_=AsyncSession,
            autoflush=False,
            expire_on_commit=False,
        )

    @property
    def configured(self) -> bool:
        return self._sessions is not None

    def require_configured(self) -> async_sessionmaker[AsyncSession]:
        if self._sessions is None:
            raise DatabaseConfigurationError(
                "PostgreSQL is not configured; set SGA_DATABASE_URL before using database-backed features"
            )
        return self._sessions

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        sessions = self.require_configured()
        try:
            async with sessions() as session, session.begin():
                yield session
        except SQLAlchemyError as exc:
            raise DatabaseOperationError(
                "PostgreSQL transaction failed; no in-memory persistence fallback is available"
            ) from exc

    async def dispose(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
