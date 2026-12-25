"""SQLite-совместимые cursor/context adapters поверх asyncpg."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple

import asyncpg

from app._database.shared import logger


def _convert_placeholders(query: str) -> str:
    """Convert SQLite-style '?' placeholders to PostgreSQL '$N' format.

    Uses SQL standard quote parsing ('' or "" escapes inside literals)
    to avoid replacing '?' inside string literals while correctly handling
    literals ending with backslashes such as ESCAPE '\\'.
    """
    result = []
    param_count = 0
    i = 0
    in_string = False
    string_char = None

    while i < len(query):
        char = query[i]

        if char in ("'", '"'):
            if not in_string:
                in_string = True
                string_char = char
                result.append(char)
            elif char == string_char:
                # In SQL, two consecutive quotes ('' or "") represent an escaped quote in the literal
                if i + 1 < len(query) and query[i + 1] == char:
                    result.append(char)
                    result.append(char)
                    i += 1
                else:
                    in_string = False
                    string_char = None
                    result.append(char)
            else:
                result.append(char)
        elif char == '?' and not in_string:
            param_count += 1
            result.append(f"${param_count}")
        else:
            result.append(char)

        i += 1

    return ''.join(result)


def _needs_returning(query: str) -> bool:
    """Check if an INSERT query needs RETURNING id appended.

    Only appends for simple INSERT statements that don't already have RETURNING.
    Uses word-boundary check to avoid false positives on 'INSERT' inside literals.
    """
    upper = query.strip().upper()
    if not upper.startswith("INSERT"):
        return False
    if "RETURNING" in upper:
        return False
    # Only append for direct INSERT INTO (not subqueries or CTEs containing INSERT)
    if "SELECT" in upper or "WITH" in upper:
        return False
    return True


def _returns_rows(query: str) -> bool:
    """Return whether asyncpg must execute the statement through ``fetch``."""
    upper = query.strip().upper()
    return upper.startswith(("SELECT", "WITH")) or bool(
        re.search(r"\bRETURNING\b", upper)
    )


class CursorMock:
    """Async context manager emulating a DB-API cursor over asyncpg.

    Used by the legacy Database.execute() interface.
    """

    def __init__(self, conn: asyncpg.Connection, query: str, args: list) -> None:
        self.conn = conn
        self.query = query
        self.args = args
        self._rows: list = []
        self._lastrowid: Optional[int] = None

    async def __aenter__(self) -> "CursorMock":
        q = _convert_placeholders(self.query)

        try:
            if _needs_returning(q):
                q += " RETURNING id"
                row = await self.conn.fetchrow(q, *self.args)
                if row:
                    self._lastrowid = row.get("id")
                    self._rows = [row]
            elif _returns_rows(q):
                self._rows = await self.conn.fetch(q, *self.args)
            else:
                await self.conn.execute(q, *self.args)
        except Exception as e:
            logger.error("[DB ERROR] %s | Query: %s", e, q[:200])
            raise

        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    @property
    def lastrowid(self) -> Optional[int]:
        return self._lastrowid

    async def fetchone(self) -> Optional[Any]:
        return self._rows[0] if self._rows else None

    async def fetchall(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._rows]


class PgCursor:
    """PostgreSQL cursor wrapper used by SqliteEmulator.

    Handles SQLite-to-PostgreSQL query translation including
    placeholder conversion and INSERT OR REPLACE rewriting.
    """

    def __init__(self, conn: asyncpg.Connection, query: str, args: Optional[list]) -> None:
        self.conn = conn
        self.query = query
        self.args: list = args if args else []
        self.description: List[Tuple[str]] = []
        self._rows: list = []
        self._executed = False

    async def _execute(self) -> None:
        if self._executed:
            return  # Уже выполнено

        q = self.query
        args = self.args

        # Translate SQLite 'INSERT OR REPLACE' → PostgreSQL 'ON CONFLICT'
        if "OR REPLACE" in q.upper() and "sessions" in q.lower():
            q = q.replace("INSERT OR REPLACE", "INSERT")
            q += " ON CONFLICT (token) DO UPDATE SET data = EXCLUDED.data"

        q = _convert_placeholders(q)

        try:
            if _returns_rows(q):
                self._rows = await self.conn.fetch(q, *args)
                if self._rows:
                    self.description = [(k,) for k in self._rows[0].keys()]
            else:
                await self.conn.execute(q, *args)
            self._executed = True
        except Exception as e:
            # Arguments may contain full VPN configs, bearer tokens and private
            # keys. PostgreSQL error details may echo them as well.
            operation = q.lstrip().split(None, 1)[0].upper() if q.strip() else "UNKNOWN"
            query_id = hashlib.sha256(q.encode("utf-8")).hexdigest()[:12]
            logger.error(
                "[PG ERROR] operation=%s query_id=%s error_type=%s",
                operation,
                query_id,
                type(e).__name__,
            )
            raise

    async def fetchone(self) -> Optional[tuple]:
        if not self._rows and not self.description:
            await self._execute()
        return tuple(self._rows[0].values()) if self._rows else None

    async def fetchall(self) -> List[tuple]:
        if not self._rows and not self.description:
            await self._execute()
        return [tuple(r.values()) for r in self._rows]

    async def __aenter__(self) -> "PgCursor":
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass


class SqliteEmulator:
    """Async context manager providing SQLite-compatible API over asyncpg pool."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool
        self.conn: Optional[asyncpg.Connection] = None

    async def __aenter__(self) -> "SqliteEmulator":
        self.conn = await self.pool.acquire()
        return self

    async def __aexit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        if self.conn:
            await self.pool.release(self.conn)

    async def execute(self, query: str, args: Optional[list] = None) -> PgCursor:
        cursor = PgCursor(self.conn, query, args)
        await cursor._execute()
        return cursor

    def transaction(self):
        if self.conn is None:
            raise RuntimeError("Database connection is not acquired")
        return self.conn.transaction()

    async def commit(self) -> None:
        pass  # asyncpg auto-commits
