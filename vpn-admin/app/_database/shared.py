"""Общие настройки PostgreSQL для модульного слоя базы данных."""

import logging
import os
from urllib.parse import quote_plus

from app.config import settings


logger = logging.getLogger("app.database")
PG_USER = settings.pg_user if settings.use_postgresql else os.getenv("PG_USER", "vpn_saas")
PG_PASS = settings.pg_pass if settings.use_postgresql else os.getenv("PG_PASS", "")
PG_HOST = settings.pg_host if settings.use_postgresql else os.getenv("PG_HOST", "127.0.0.1")
PG_DB = settings.pg_db if settings.use_postgresql else os.getenv("PG_DB", "vpn_db")


def mask_password(dsn: str) -> str:
    """Mask password in DSN string for safe logging."""
    try:
        if "://" in dsn and "@" in dsn:
            start = dsn.index("://") + 3
            end = dsn.index("@")
            if ":" in dsn[start:end]:
                user_end = dsn.index(":", start)
                return dsn[:user_end + 1] + "***" + dsn[end:]
    except (ValueError, IndexError):
        pass
    return dsn


PG_DSN = (
    settings.pg_dsn
    if settings.use_postgresql
    else f"postgresql://{quote_plus(PG_USER)}:{quote_plus(PG_PASS)}@{PG_HOST}/{PG_DB}"
)
logger.info(
    "PostgreSQL configured for user '%s' on host '%s', database '%s'",
    PG_USER,
    PG_HOST,
    PG_DB,
)
