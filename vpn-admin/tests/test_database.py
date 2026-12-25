"""Тесты слоя совместимости и стартовых миграций PostgreSQL."""

import base64
import json
import zlib
from contextlib import asynccontextmanager

import pytest

from app.database import Database, _convert_placeholders
from app.protocols import ProtocolManager, _without_peer_block
from app.routers._shared.user_cleanup import _delete_user_records


def test_placeholder_conversion_skips_quoted_question_marks():
    query = "SELECT '?' AS literal, value FROM items WHERE a=? AND b='still ?' AND c=?"

    assert _convert_placeholders(query) == (
        "SELECT '?' AS literal, value FROM items WHERE a=$1 AND b='still ?' AND c=$2"
    )


def test_placeholder_conversion_handles_escape_clause():
    query = r"SELECT c.id FROM clients WHERE c.config LIKE ? ESCAPE '\\' OR c.config LIKE ? ESCAPE '\\'"

    assert _convert_placeholders(query) == (
        r"SELECT c.id FROM clients WHERE c.config LIKE $1 ESCAPE '\\' OR c.config LIKE $2 ESCAPE '\\'"
    )

    # In regular Python string literals, '\\' evaluates to a single backslash
    literal_query = """SELECT c.id FROM clients WHERE c.config LIKE ? ESCAPE '\\' OR c.config LIKE ? ESCAPE '\\'"""
    assert _convert_placeholders(literal_query) == (
        """SELECT c.id FROM clients WHERE c.config LIKE $1 ESCAPE '\\' OR c.config LIKE $2 ESCAPE '\\'"""
    )


def test_placeholder_conversion_handles_doubled_quotes():
    query = "SELECT 'it''s ?' FROM items WHERE x=? AND y='still ''?'"

    assert _convert_placeholders(query) == (
        "SELECT 'it''s ?' FROM items WHERE x=$1 AND y='still ''?'"
    )


def test_remove_peer_block_preserves_other_peers():
    first_key = "A" * 43 + "="
    target_key = "B" * 43 + "="
    last_key = "C" * 43 + "="
    lines = (
        "[Interface]\nAddress = 10.8.0.1/24\n\n"
        f"[Peer]\nPublicKey = {first_key}\nAllowedIPs = 10.8.0.2/32\n\n"
        f"[Peer]\nPublicKey = {target_key}\nAllowedIPs = 10.8.0.3/32\n\n"
        f"[Peer]\nPublicKey = {last_key}\nAllowedIPs = 10.8.0.4/32\n"
    ).splitlines(keepends=True)

    result = "".join(_without_peer_block(lines, target_key))

    assert first_key in result
    assert target_key not in result
    assert last_key in result


def test_vpn_key_contains_qt_uncompressed_size_header():
    source = {"defaultContainer": "amnezia-awg", "value": "тест"}

    vpn_key = ProtocolManager.config_to_vpn_key(source)
    payload = vpn_key.removeprefix("vpn://")
    payload += "=" * (-len(payload) % 4)
    encoded = base64.urlsafe_b64decode(payload)
    decoded = zlib.decompress(encoded[4:])

    assert int.from_bytes(encoded[:4], byteorder="big") == len(decoded)
    assert json.loads(decoded) == source


@pytest.mark.asyncio
async def test_user_cleanup_executes_only_fixed_delete_queries():
    calls = []

    class FakeConnection:
        async def execute(self, query, values=()):
            calls.append((query, values))
            return self

        async def fetchall(self):
            return [("feedback",), ("user_logs",)]

    await _delete_user_records(FakeConnection(), 42)

    queries = [query for query, _ in calls]
    assert "DELETE FROM feedback WHERE tg_id::bigint=?" in queries
    assert "DELETE FROM user_logs WHERE tg_id::bigint=?" in queries
    assert "DELETE FROM tg_users WHERE tg_id=?" in queries
    assert all(
        values == (42,) for query, values in calls if "information_schema" not in query
    )


@pytest.mark.asyncio
async def test_fresh_database_migration_creates_shared_base_schema():
    statements = []

    class FakeConnection:
        async def execute(self, query, *args):
            statements.append(query)

        async def fetchval(self, query):
            return 1

        async def fetchrow(self, query, *args):
            from app.tariff_prices import default_catalog

            return {
                "prices": default_catalog(), "revision": 1,
                "schema_version": 2, "previous_prices": None,
            }

        @asynccontextmanager
        async def transaction(self):
            yield self

    class AcquireContext:
        async def __aenter__(self):
            return FakeConnection()

        async def __aexit__(self, *args):
            return None

    class FakePool:
        def acquire(self):
            return AcquireContext()

    database = Database()
    database._pool = FakePool()

    await database._run_migrations()

    schema = "\n".join(statements)
    for table in (
        "users",
        "tg_users",
        "clients",
        "sessions",
        "user_actions",
        "support_ticket_messages",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in schema
