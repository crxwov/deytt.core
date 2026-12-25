import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import Response

from app import routers
from app.routers import user_detail, user_security


def _routes(app):
    for route in app.routes:
        contexts = getattr(route, "effective_route_contexts", None)
        yield from contexts() if contexts else (route,)


def _request(path, method="GET", headers=()):
    return Request({"type": "http", "method": method, "path": path, "headers": list(headers), "query_string": b""})


class _Cursor:
    def __init__(self, rows=(), columns=()):
        self.rows = list(rows)
        self.description = [(column,) for column in columns]

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return self.rows


class _UserPageDB:
    def __init__(self):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def execute(self, query, args=()):
        query = " ".join(query.split())
        self.calls.append((query, args))
        if query.startswith("SELECT COUNT(*) FROM tg_users u"):
            return _Cursor([(51,)])
        if "SELECT u.tg_id" in query and "FROM tg_users u" in query:
            return _Cursor([(42001, "alice", "Alice", None, 0, "user", "ru", datetime(2026, 11, 1), "premium", None, None, 1)])
        if "FROM clients WHERE is_active=1 AND tg_id IS NOT NULL" in query or "FROM user_actions" in query:
            return _Cursor([])
        if query.startswith("SELECT COUNT(*) FROM tg_users WHERE blocked_at"):
            return _Cursor([(3,)])
        if query.startswith("SELECT COUNT(*) FROM tg_users"):
            return _Cursor([(100,)])
        if query.startswith("SELECT access_type, blocked_at"):
            return _Cursor([])
        raise AssertionError(query)


class _ActionHistoryUserPageDB(_UserPageDB):
    def __init__(self):
        super().__init__()
        self.action_db = sqlite3.connect(":memory:")
        self.action_db.execute(
            "CREATE TABLE user_actions (id INTEGER PRIMARY KEY, tg_id INTEGER, "
            "action_type TEXT, payload TEXT, timestamp TEXT)"
        )
        self.action_db.executemany(
            "INSERT INTO user_actions VALUES (?, ?, ?, ?, ?)",
            [
                (index, 42001, "user_updated", f"first-{index}", f"2026-11-02 00:00:{index:02d}")
                for index in range(31, 0, -1)
            ] + [(32, 42002, "keys_created", "second-user", "2026-11-01 23:59:59")],
        )

    async def execute(self, query, args=()):
        normalized = " ".join(query.split())
        if "SELECT u.tg_id" in normalized and "FROM tg_users u" in normalized:
            self.calls.append((normalized, args))
            return _Cursor([
                (42001, "alice", "Alice", None, 0, "user", "ru", datetime(2026, 11, 1), "premium", None, None, 1),
                (42002, "bob", "Bob", None, 0, "user", "ru", datetime(2026, 11, 1), "premium", None, None, 1),
            ])
        if "FROM user_actions" in normalized:
            self.calls.append((normalized, args))
            sqlite_query = re.sub(r"\$\d+", "?", normalized)
            return _Cursor(self.action_db.execute(sqlite_query, args).fetchall())
        return await super().execute(query, args)


class _UserDetailDB:
    user_columns = (
        "tg_id", "username", "first_name", "role", "blocked_at", "access_type", "registered_at",
        "subscription_expires_at", "subscription_tariff_code", "subscription_device_limit",
        "subscription_unlimited_devices", "subscription_traffic_limit_bytes", "subscription_traffic_used_bytes",
    )
    client_columns = ("id", "name", "type", "ip_address", "is_active", "created_at", "is_happ_subscription")
    device_columns = ("id", "device_os", "os_version", "device_model", "last_seen", "blocked_at")

    def __init__(self):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def execute(self, query, args=()):
        query = " ".join(query.split())
        self.calls.append((query, args))
        if "FROM tg_users" in query:
            return _Cursor([(42001, "alice", "Alice", "user", None, "premium", datetime(2026, 10, 1), None, "pro", 3, False, 10 * 1024**3, 1024)], self.user_columns)
        if "SUM(CASE WHEN blocked_at IS NULL THEN 1 ELSE 0 END)" in query:
            return _Cursor([(101, 1)])
        if "FROM happ_devices" in query:
            return _Cursor([(91, "ios", "18.0", "iPhone", datetime(2026, 11, 2, tzinfo=timezone.utc), None)], self.device_columns)
        if "FROM clients c" in query and "c.tg_id IS NULL" in query:
            return _Cursor([])
        if "FROM clients" in query:
            return _Cursor([
                (7, "happ-access", "hysteria", "10.0.0.1", True, datetime(2026, 10, 2), True),
                (8, "old-awg", "wireguard", "10.0.0.2", False, datetime(2026, 9, 2), False),
            ], self.client_columns)
        if "FROM user_actions" in query:
            return _Cursor([])
        raise AssertionError(query)


def test_users_page_styles_and_mobile_table_scrolling_are_accessible():
    root = Path(__file__).resolve().parents[1]
    template = (root / "templates" / "users.html").read_text(encoding="utf-8")
    base = (root / "templates" / "base.html").read_text(encoding="utf-8")
    css = (root / "static" / "css" / "users.css").read_text(encoding="utf-8")

    assert "{% block page_styles %}" in template
    assert base.index("admin-v8.css") < base.index("{% block page_styles %}")
    assert re.search(r"\.users-table\s*\{[^}]*min-width:\s*0", css)
    assert re.search(
        r"@media\s*\(max-width:\s*900px\)\s*\{[^}]*\.users-table\s*\{[^}]*min-width:\s*800px",
        css,
        re.S,
    )
    assert 'role="region" tabindex="0"' in template
    assert 'aria-label="Таблица пользователей, прокручиваемая по горизонтали"' in template


def test_hash_admin_routes_removed_and_happ_device_controls_registered():
    app = FastAPI()
    routers.register_routes(app)
    paths = {(route.path, method) for route in _routes(app) for method in getattr(route, "methods", set())}
    assert not any(path.startswith(("/admin/hashes", "/admin/api/hashes")) for path, _ in paths)
    assert ("/admin/api/tg-users/{tg_id}/happ-devices/{device_id}/revoke", "POST") in paths
    assert ("/admin/api/tg-users/{tg_id}/happ-devices/{device_id}/restore", "POST") in paths


@pytest.mark.asyncio
async def test_users_page_filters_and_paginates_on_server(monkeypatch):
    app = FastAPI()
    routers.register_routes(app)
    endpoint = next(route.endpoint for route in _routes(app) if route.path == "/admin/users")
    context, rendered = _UserPageDB(), {}
    monkeypatch.setattr(user_security, "_admin_page_allowed", lambda _request: True)
    monkeypatch.setattr(routers.db, "get_session", lambda _request: {"user_id": 1, "role": "owner", "csrf": "csrf"})
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(routers.usage_tracker, "current_snapshot", AsyncMock(return_value=({}, True, datetime(2026, 11, 2, tzinfo=timezone.utc))))
    monkeypatch.setattr(routers.templates, "TemplateResponse", lambda _request, _name, values: rendered.update(values) or Response(status_code=200))

    response = await endpoint(_request("/admin/users"), q="@Alice", status="has_access", page=99)

    assert response.status_code == 200
    count_query, count_args = next(call for call in context.calls if call[0].startswith("SELECT COUNT(*) FROM tg_users u"))
    page_query, page_args = next(call for call in context.calls if "SELECT u.tg_id" in call[0] and "FROM tg_users u" in call[0])
    assert "EXISTS (SELECT 1 FROM clients" in count_query
    assert "EXISTS (SELECT 1 FROM happ_devices" in count_query
    assert "u.access_type IN ('trial', 'premium')" in count_query
    assert count_args == ("%Alice%",)
    assert "LIMIT $2 OFFSET $3" in page_query and page_args == ("%Alice%", 50, 50)
    assert (rendered["total_count"], rendered["page"], rendered["total_pages"]) == (51, 2, 2)
    assert "q=Alice" in rendered["previous_page_url"] and "status=has_access" in rendered["previous_page_url"]


@pytest.mark.asyncio
async def test_users_page_keeps_recent_actions_for_each_user(monkeypatch):
    app = FastAPI()
    routers.register_routes(app)
    endpoint = next(route.endpoint for route in _routes(app) if route.path == "/admin/users")
    context, rendered = _ActionHistoryUserPageDB(), {}
    monkeypatch.setattr(user_security, "_admin_page_allowed", lambda _request: True)
    monkeypatch.setattr(routers.db, "get_session", lambda _request: {"user_id": 1, "role": "owner", "csrf": "csrf"})
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(routers.usage_tracker, "current_snapshot", AsyncMock(return_value=({}, True, datetime(2026, 11, 2, tzinfo=timezone.utc))))
    monkeypatch.setattr(routers.templates, "TemplateResponse", lambda _request, _name, values: rendered.update(values) or Response(status_code=200))

    response = await endpoint(_request("/admin/users"), q="", status="all", page=1)

    assert response.status_code == 200
    users = {user["tg_id"]: user for user in rendered["users"]}
    assert users[42001]["last_action"] is not None
    assert users[42002]["last_action"]["action_type"] == "keys_created"


@pytest.mark.asyncio
async def test_user_detail_omits_secrets_and_shows_happ_and_inactive_keys(monkeypatch):
    app = FastAPI()
    routers.register_routes(app)
    endpoint = next(route.endpoint for route in _routes(app) if route.path == "/admin/tg-users/{tg_id}")
    context, rendered = _UserDetailDB(), {}
    monkeypatch.setattr(user_detail, "_admin_page_allowed", lambda _request: True)
    monkeypatch.setattr(routers.db, "get_session", lambda _request: {"user_id": 1, "role": "owner", "csrf": "csrf"})
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(routers.usage_tracker, "current", AsyncMock(return_value={7: {"online": True, "rx": "1 GB", "tx": "2 GB"}}))
    monkeypatch.setattr(routers.usage_tracker, "current_snapshot", AsyncMock(return_value=({7: {"online": True, "rx": "1 GB", "tx": "2 GB"}}, True, datetime(2026, 11, 2, tzinfo=timezone.utc))))
    monkeypatch.setattr(routers.templates, "TemplateResponse", lambda _request, _name, values: rendered.update(values) or Response(status_code=200))

    response = await endpoint(42001, _request("/admin/tg-users/42001"), device_page=99)

    assert response.status_code == 200
    assert rendered["user"]["subscription_tariff_name"] == "deytt./plus"
    user_query = next(query for query, _ in context.calls if "FROM tg_users" in query)
    client_query = next(query for query, _ in context.calls if "FROM clients" in query and "c.tg_id IS NULL" not in query)
    assert "SELECT *" not in user_query and "auth_hash" not in user_query and "sub_token" not in user_query
    assert "SELECT *" not in client_query and ", config," not in client_query
    assert "auth_hash" not in rendered["user"] and "sub_token" not in rendered["user"]
    assert len(rendered["clients"]) == 2
    assert rendered["clients"][0]["display_type"] == "Happ-подписка"
    assert rendered["clients"][1]["is_active"] is False
    assert rendered["happ_devices"][0]["device_model"] == "iPhone"
    assert rendered["happ_devices_used"] == 1
    assert rendered["happ_devices_total"] == 101
    assert rendered["happ_device_page"] == 3 and rendered["happ_device_pages"] == 3
    device_query, device_args = next(
        (query, args) for query, args in context.calls
        if "FROM happ_devices" in query and "ORDER BY" in query
    )
    assert "LIMIT ? OFFSET ?" in device_query and device_args == (42001, 50, 100)
    assert "device_page=2" in rendered["happ_device_previous_url"]
    assert rendered["happ_device_next_url"] is None
    assert rendered["happ_devices"][0]["last_seen_label"] == "02.11.2026 00:00"
    assert rendered["happ_devices"][0]["last_seen_iso"] == "2026-11-02T00:00:00+00:00"
    assert all("config" not in client for client in rendered["clients"])

class _PoolContext:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        return None


class _DeviceConnection:
    def __init__(self, *, used=0):
        self.used = used
        self.queries = []
        self.device_blocked_at = datetime(2026, 10, 1, tzinfo=timezone.utc)

    def transaction(self):
        return _PoolContext(self)

    async def fetchrow(self, query, *args):
        self.queries.append((" ".join(query.split()), args))
        if "UPDATE happ_devices" in query:
            return {"id": args[0], "blocked_at": self.device_blocked_at}
        if "FROM tg_users" in query:
            return {
                "subscription_device_limit": 3,
                "subscription_unlimited_devices": False,
                "subscription_tariff_code": "pro",
                "subscription_expires_at": None,
                "blocked_at": None,
            }
        if "FROM happ_devices" in query:
            return {"id": args[0], "blocked_at": self.device_blocked_at}
        raise AssertionError(query)

    async def fetchval(self, query, *args):
        self.queries.append((" ".join(query.split()), args))
        return self.used

    async def execute(self, query, *args):
        self.queries.append((" ".join(query.split()), args))


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _PoolContext(self.connection)


@pytest.mark.asyncio
async def test_admin_can_revoke_happ_device_and_response_states_enforcement(monkeypatch):
    app = FastAPI()
    routers.register_routes(app)
    endpoint = next(
        route.endpoint for route in _routes(app)
        if route.path == "/admin/api/tg-users/{tg_id}/happ-devices/{device_id}/revoke"
    )
    connection = _DeviceConnection()
    monkeypatch.setattr(routers.db, "_pool", _Pool(connection))
    monkeypatch.setattr(routers.db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })

    response = await endpoint(42001, 91, _request(
        "/admin/api/tg-users/42001/happ-devices/91/revoke", "POST",
        [(b"x-csrf-token", b"csrf")],
    ))

    assert response.status_code == 200
    assert b'"active_tunnel_terminated":false' in response.body
    assert b'"enforcement":"subscription_refresh"' in response.body
    assert any("UPDATE happ_devices SET blocked_at" in query for query, _ in connection.queries)


@pytest.mark.asyncio
async def test_admin_restore_happ_device_respects_device_limit(monkeypatch):
    app = FastAPI()
    routers.register_routes(app)
    endpoint = next(
        route.endpoint for route in _routes(app)
        if route.path == "/admin/api/tg-users/{tg_id}/happ-devices/{device_id}/restore"
    )
    connection = _DeviceConnection(used=3)
    monkeypatch.setattr(routers.db, "_pool", _Pool(connection))
    monkeypatch.setattr(routers.db, "get_session", lambda _request: {
        "user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf",
    })

    response = await endpoint(42001, 91, _request(
        "/admin/api/tg-users/42001/happ-devices/91/restore", "POST",
        [(b"x-csrf-token", b"csrf")],
    ))

    assert response.status_code == 409
    assert b'"device_limit":3' in response.body
    assert not any(query.startswith("UPDATE happ_devices") for query, _ in connection.queries)


@pytest.mark.asyncio
async def test_user_sensitive_mutations_require_fresh_step_up(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware, is_sensitive_admin_action

    paths = (
        "/admin/api/users/+42001/ban",
        "/admin/api/users/42001/reset-keys",
        "/admin/api/tg-users/42001/happ-devices/91/revoke",
        "/admin/api/tg-users/42001/forget",
        "/admin/client/delete/91",
    )
    for path in paths:
        assert is_sensitive_admin_action("POST", path)

    async def resolve(_token):
        return {"user_id": 1, "role": "owner", "mfa_verified": True, "csrf": "csrf", "step_up_until": 0}

    monkeypatch.setattr(db, "resolve_session", resolve)
    request = Request({
        "type": "http", "method": "POST", "path": paths[0],
        "headers": [(b"cookie", b"session_token=opaque"), (b"x-csrf-token", b"csrf")],
        "query_string": b"", "server": ("deytt.space", 443), "scheme": "https",
    })

    async def call_next(_request):
        raise AssertionError("sensitive user action must stop for step-up")

    async def app(_scope, _receive, _send):
        return None

    response = await AdminSessionMiddleware(app).dispatch(request, call_next)

    assert response.status_code == 428
    assert b"/admin/security/step-up" in response.body
