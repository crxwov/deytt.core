"""Совместимый публичный фасад модульного PostgreSQL-слоя."""

from app._database.compat import (
    CursorMock,
    PgCursor,
    SqliteEmulator,
    _convert_placeholders,
    _needs_returning,
    _returns_rows,
)
from app._database.connection import ConnectionMixin
from app._database.migrations import MigrationMixin
from app._database.repositories import (
    AdminRepositoryMixin,
    ServerRepositoryMixin,
    SessionRepositoryMixin,
)
from app._database.shared import (
    PG_DB,
    PG_HOST,
    PG_PASS,
    PG_USER,
    logger,
    mask_password as _mask_password,
    settings,
)


class Database(
    ConnectionMixin,
    MigrationMixin,
    ServerRepositoryMixin,
    AdminRepositoryMixin,
    SessionRepositoryMixin,
):
    """Пул, миграции и repositories с прежним публичным контрактом."""


db = Database()


__all__ = [
    "CursorMock",
    "Database",
    "PgCursor",
    "SqliteEmulator",
    "db",
    "_convert_placeholders",
    "_mask_password",
    "_needs_returning",
    "_returns_rows",
]
