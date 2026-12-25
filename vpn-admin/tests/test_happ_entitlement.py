"""Account subscriptions remain usable after every AWG client is revoked."""

from datetime import datetime, timedelta
from contextlib import asynccontextmanager
import json
import logging
import sqlite3
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from starlette.requests import Request

from app.routers import hysteria_auth, subscriptions


class Cursor:
    def __init__(self, cursor):
        self.cursor = cursor

    async def fetchone(self):
        return self.cursor.fetchone()

    async def fetchall(self):
        return self.cursor.fetchall()


class Database:
    """Execute the route's actual joins against an empty clients table."""

    def __init__(self, access="premium", blocked=None, tariff="custom_3_1", expired=False):
        self.conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
        self.expiry = datetime.utcnow() + timedelta(days=-1 if expired else 10)
        self.conn.executescript("""
            CREATE TABLE tg_users (
                tg_id INTEGER, username TEXT, sub_token TEXT, access_type TEXT,
                blocked_at TIMESTAMP, subscription_expires_at TIMESTAMP,
                subscription_device_limit INTEGER, subscription_tariff_code TEXT,
                subscription_unlimited_devices INTEGER,
                subscription_bonus_devices INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE clients (
                id INTEGER, name TEXT, tg_id INTEGER, is_active INTEGER,
                type TEXT, config TEXT
            );
            CREATE TABLE happ_devices (tg_id INTEGER, blocked_at TIMESTAMP);
        """)
        self.conn.execute(
            "INSERT INTO tg_users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (123, "test_user", "test-token", access, blocked, self.expiry, None, tariff, 0),
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def execute(self, query, args=()):
        return Cursor(self.conn.execute(query, args))

    @asynccontextmanager
    async def transaction(self):
        yield self


def endpoint(module, path):
    app = FastAPI()
    module.register(app)
    return next(route.endpoint for route in app.routes if route.path == path)


@pytest.fixture
def account(monkeypatch):
    databases = []

    def create(**kwargs):
        database = Database(**kwargs)
        databases.append(database)
        monkeypatch.setattr(subscriptions.db, "connect", lambda: database)
        return database

    monkeypatch.setattr(subscriptions, "_happ_device_is_blocked", AsyncMock(return_value=False))
    monkeypatch.setattr(subscriptions, "_record_happ_device", AsyncMock())
    monkeypatch.setattr(subscriptions, "_active_server_host_for_connection", AsyncMock(return_value="vpn.example"))
    monkeypatch.setattr(subscriptions, "_happ_userinfo_for_clients", AsyncMock(
        side_effect=lambda expiry, *args, **kwargs: f"upload=0; download=0; total=0; expire={expiry}",
    ))
    monkeypatch.setattr(subscriptions.protocols, "get_profiles", AsyncMock(return_value=[{"protocol": "hysteria2"}]))
    monkeypatch.setattr(subscriptions.protocols, "generate_happ_country_uris", Mock(
        return_value=["vless://test@vpn.example:443#NL", "hysteria2://test@vpn.example:443#NL"],
    ))
    monkeypatch.setattr(subscriptions.protocols, "generate_happ_routing_profile", lambda: "")
    yield create
    for database in databases:
        database.conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("format", ["text", "hysteria"])
@pytest.mark.parametrize("state", [{}, {"expired": True}, {"access": "none"},
                                  {"blocked": datetime(2026, 1, 1)},
                                  {"tariff": "proxy_only"}, {"tariff": "custom_0_1"}])
async def test_happ_uses_account_entitlement_without_client_rows(account, format, state):
    account(**state)
    request = Request({"type": "http", "method": "GET", "path": "/sub/token/test-token",
                       "query_string": f"format={format}".encode(),
                       "headers": [(b"user-agent", b"Happ/4.8.0")]})

    response = await endpoint(subscriptions, "/sub/token/{token}")("test-token", request)

    assert response.status_code == 200
    if state:
        assert "expire=0" in response.headers["subscription-userinfo"]
        assert b"hysteria2://" not in response.body
        assert b"vless://" not in response.body
    else:
        assert b"hysteria2://test@vpn.example:443#NL" in response.body
        assert b"vless://test@vpn.example:443#NL" in response.body
        assert "expire=0" not in response.headers["subscription-userinfo"]


@pytest.mark.asyncio
async def test_happ_admission_receives_paid_and_bonus_slots(account, monkeypatch):
    database = account(tariff="custom_16_1")
    database.conn.execute("UPDATE tg_users SET subscription_bonus_devices=6")
    allow_device = AsyncMock(return_value=True)
    monkeypatch.setattr(subscriptions, "_happ_device_is_allowed", allow_device)
    request = Request({
        "type": "http", "method": "GET", "path": "/sub/token/test-token",
        "query_string": b"format=text", "headers": [(b"user-agent", b"Happ/4.8.0")],
    })

    await endpoint(subscriptions, "/sub/token/{token}")("test-token", request)

    allow_device.assert_awaited_once_with(database, 123, request, 22)


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["text", "hysteria"])
@pytest.mark.parametrize("usage_bytes,expected", [
    (0, True),
    (15_000_000_000, True),
    (30_000_000_000, False),
    (35_000_000_000, False),
])
async def test_happ_lte_available_under_monthly_limit(account, monkeypatch, fmt, usage_bytes, expected):
    account()
    async def fake_usage(tg_id, conn=None):
        return usage_bytes
    monkeypatch.setattr(subscriptions, "lte_monthly_usage", fake_usage)
    monkeypatch.setattr(subscriptions.settings, "vless_uuid_namespace",
                        "00000000-0000-4000-8000-000000000000")
    request = Request({"type": "http", "method": "GET", "path": "/sub/token/test-token",
                       "query_string": f"format={fmt}".encode(),
                       "headers": [(b"user-agent", b"Happ/4.8.0")]})
    response = await endpoint(subscriptions, "/sub/token/{token}")("test-token", request)
    lines = response.body.decode().splitlines()
    uris = [line for line in lines if line.startswith(("vless://", "hysteria2://"))]
    assert response.status_code == 200
    assert len(uris) == (3 if expected else 2)
    if expected:
        assert "front.deytt.space" in uris[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("access,usage_bytes,expected_header", [
    ("trial", 500_000_000, True),
    ("trial", 1_000_000_000, False),
    ("premium", 15_000_000_000, True),
    ("premium", 30_000_000_000, False),
])
async def test_connect_client_singbox_lte_header_quota(account, monkeypatch, access, usage_bytes, expected_header):
    account(access=access)
    async def fake_usage(tg_id, conn=None):
        return usage_bytes
    monkeypatch.setattr(subscriptions, "lte_monthly_usage", fake_usage)
    monkeypatch.setattr(subscriptions.settings, "vless_uuid_namespace",
                        "00000000-0000-4000-8000-000000000000")
    monkeypatch.setattr(
        subscriptions.protocols,
        "generate_singbox_subscription",
        AsyncMock(return_value={"outbounds": [{"type": "urltest", "tag": "🇪🇺 автоподбор"}]}),
    )
    request = Request({
        "type": "http", "method": "GET", "path": "/sub/token/test-token",
        "query_string": b"format=singbox",
        "headers": [(b"user-agent", b"deytt-connect/0.11.125"), (b"x-deytt-client", b"deytt-connect-android")]
    })
    response = await endpoint(subscriptions, "/sub/token/{token}")("test-token", request)
    assert response.status_code == 200
    if expected_header:
        assert "x-deytt-cdn-lte" in {k.lower(): v for k, v in response.headers.items()}
    else:
        assert "x-deytt-cdn-lte" not in {k.lower(): v for k, v in response.headers.items()}
    assert response.headers["subscription-autoconnect"] == "1"


@pytest.mark.asyncio
@pytest.mark.parametrize("usage_bytes,expected", [
    (0, True),
    (500_000_000, True),
    (1_000_000_000, False),
    (2_000_000_000, False),
])
async def test_happ_lte_trial_enforces_1gb_limit(account, monkeypatch, usage_bytes, expected):
    account(access="trial")
    async def fake_usage(tg_id, conn=None):
        return usage_bytes
    monkeypatch.setattr(subscriptions, "lte_monthly_usage", fake_usage)
    monkeypatch.setattr(subscriptions.settings, "vless_uuid_namespace",
                        "00000000-0000-4000-8000-000000000000")
    request = Request({"type": "http", "method": "GET", "path": "/sub/token/test-token",
                       "query_string": b"format=hysteria",
                       "headers": [(b"user-agent", b"Happ/4.8.0")]})
    response = await endpoint(subscriptions, "/sub/token/{token}")("test-token", request)
    lines = response.body.decode().splitlines()
    uris = [line for line in lines if line.startswith(("vless://", "hysteria2://"))]
    assert response.status_code == 200
    assert len(uris) == (3 if expected else 2)
    if expected:
        assert "front.deytt.space" in uris[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", [{}, {"expired": True}, {"access": "none"},
                                  {"blocked": datetime(2026, 1, 1)},
                                  {"tariff": "proxy_only"}, {"tariff": "custom_0_1"}])
async def test_hysteria_auth_uses_account_entitlement_without_client_rows(account, state):
    account(**state)

    async def receive():
        return {"type": "http.request", "body": b'{"auth":"test-token","addr":"client"}',
                "more_body": False}

    request = Request({"type": "http", "method": "POST", "path": "/api/hysteria-auth",
                       "headers": []}, receive)
    response = await endpoint(hysteria_auth, "/api/hysteria-auth")(request)
    result = json.loads(response.body)

    assert response.status_code == 200
    assert result["ok"] is (not state)
    if not state:
        assert result["id"] == "hysteria_user_123"


@pytest.mark.asyncio
async def test_hysteria_auth_does_not_log_untrusted_address(caplog):
    body = json.dumps({"auth": "", "addr": "client\r\n[INJECTED]"}).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    request = Request({
        "type": "http", "method": "POST", "path": "/api/hysteria-auth",
        "headers": [],
    }, receive)

    with caplog.at_level(logging.WARNING):
        response = await endpoint(hysteria_auth, "/api/hysteria-auth")(request)

    assert response.status_code == 200
    assert "[INJECTED]" not in caplog.text
