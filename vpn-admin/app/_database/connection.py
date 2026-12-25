"""Создание пула и совместимые точки выполнения запросов."""

from typing import Any, Dict, Optional

import asyncpg

from app._database.compat import CursorMock, SqliteEmulator
from app._database.shared import PG_DSN, PG_HOST, PG_USER, logger, settings


class ConnectionMixin:
    def __init__(self) -> None:
        self._pool: Optional[asyncpg.Pool] = None
        self._sessions: Dict[str, Dict[str, Any]] = {}

    async def init(self) -> None:
        """Initialize connection pool and run startup tasks."""
        self._pool = await asyncpg.create_pool(
            dsn=PG_DSN,
            min_size=settings.pg_pool_min_size,
            max_size=settings.pg_pool_max_size,
            command_timeout=30,
        )
        logger.info(
            "[DB] Pool created for user '%s' on host '%s': min=%d, max=%d",
            PG_USER,
            PG_HOST,
            settings.pg_pool_min_size,
            settings.pg_pool_max_size,
        )
        await self._run_migrations()
        await self._ensure_admin()
        await self._load_sessions()

    def connect(self) -> "SqliteEmulator":
        """Return a SQLite-compatible async context manager."""
        return SqliteEmulator(self._pool)

    async def execute(self, query: str, args: Optional[list] = None) -> CursorMock:
        """Execute a query using the CursorMock interface."""
        async with self._pool.acquire() as conn:
            cursor = CursorMock(conn, query, args or [])
            async with cursor:
                return cursor
