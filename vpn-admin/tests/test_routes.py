"""Регрессии маршрутов управления пользователями и существующими ключами."""

from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

from app import routers
from app.awg_config import STANDARD_AWG_PORT
from app.routers import (
    _is_browser_request,
    _subscription_url_for_request,
    _extract_host_from_addr,
    _extract_hysteria_sub_token,
    _hysteria_client_id_matches,
    register_routes,
)
from app.routers import subscriptions as subscription_routes
from app.routers import operations as operation_routes
from app.routers import system as system_routes
from app.routers.clients import mutations as client_mutations
from app.routers import user_detail as user_detail_routes


def iter_registered_routes(app):
    """Expand lazy included routers used by current FastAPI releases."""
    for route in app.routes:
        effective_routes = getattr(route, "effective_route_contexts", None)
        if effective_routes:
            yield from effective_routes()
        else:
            yield route


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("deytt./custom @example_user", "deytt./custom @example_user"),
        ("deytt./ultra @example_peer", "deytt./ultra @example_peer"),
        ("deytt./family", "deytt./family"),
        ("deytt./max @valid_user", "deytt./max @valid_user"),
        ("deytt./pro", "deytt./pro"),
        ("deytt./root @valid_user", "deytt"),
        ("deytt./custom @invalid-name", "deytt"),
    ],
)
def test_amnezia_profile_description_allows_only_expected_labels(value, expected):
    assert subscription_routes._amnezia_profile_description(value) == expected


def test_user_mutation_routes_are_registered_once():
    app = FastAPI()
    register_routes(app)
    signatures = Counter(
        (route.path, method)
        for route in iter_registered_routes(app)
        for method in getattr(route, "methods", set())
    )

    for path in (
        "/admin/api/users/{tg_id}/ban",
        "/admin/api/users/{tg_id}/unblock",
        "/admin/api/users/{tg_id}/reset-keys",
        "/admin/api/users/{tg_id}/attach-client",
        "/admin/api/ops/xray-sync",
    ):
        assert signatures[(path, "POST")] == 1
    for path in ("/admin/renewals", "/admin/renewals/export.csv"):
        assert signatures[(path, "GET")] == 1


def test_admin_login_page_is_reachable_with_or_without_trailing_slash():
    from main import app

    client = TestClient(app, follow_redirects=False)
    for path in ("/admin", "/admin/"):
        response = client.get(path)
        assert response.status_code in (200, 303)


def test_unreferenced_legacy_system_apis_are_not_registered():
    app = FastAPI()
    register_routes(app)
    signatures = Counter(
        (route.path, method)
        for route in iter_registered_routes(app)
        for method in getattr(route, "methods", set())
    )

    assert signatures[("/admin/api/clients/search", "GET")] == 0
    assert signatures[("/admin/api/stats/protocols", "GET")] == 0
    assert signatures[("/admin/api/system/stats", "GET")] == 1
    assert signatures[("/admin/api/clients/mass-delete", "POST")] == 1


@pytest.mark.asyncio
async def test_observer_can_read_system_stats_through_role_guard(monkeypatch):
    app = FastAPI()
    system_routes.register(app)
    endpoint = next(
        route.endpoint for route in app.routes
        if getattr(route, "path", "") == "/api/system/stats"
    )
    monkeypatch.setattr(
        system_routes.db, "get_session",
        lambda _request: {"user_id": 9, "role": "observer", "mfa_verified": True},
    )
    monkeypatch.setattr(
        system_routes.db, "check_auth",
        lambda _request: pytest.fail("system stats must use the role-aware guard"),
    )

    async def run_command(*command):
        return {
            "top": "%Cpu(s): 2.0 us, 98.0 id",
            "free": "Mem: 1000 250 750",
            "df": "Filesystem Size Used Avail Use% Mounted\n/dev/sda 20G 5G 15G 25% /",
            "uptime": "up 1 hour",
            "cat": "0.10 0.20 0.30 1/2 3",
        }[command[0]]

    monkeypatch.setattr(system_routes.protocols, "_run_cmd", run_command)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/api/system/stats",
        "headers": [], "query_string": b"",
    })

    response = await endpoint(request)

    assert response.status_code == 200
    assert json.loads(response.body)["uptime"] == "up 1 hour"


def test_extract_hysteria_sub_token_rejects_invalid_config():
    assert _extract_hysteria_sub_token('{"sub_token": " token "}') == "token"
    assert _extract_hysteria_sub_token("not-json") == ""
    assert _extract_hysteria_sub_token("[]") == ""


def test_hysteria_client_id_matches_multi_subscription_formats():
    assert _hysteria_client_id_matches(
        "hysteria_sample_user_42",
        client_db_id=42,
        client_name="client-key",
        config='{"sub_token": "secret-token"}',
        tg_username="@sample_user",
    )
    assert _hysteria_client_id_matches(
        "hysteria_admin_client-key_42",
        client_db_id=42,
        client_name="client-key",
        config="{}",
    )
    assert _hysteria_client_id_matches(
        "secret-token",
        client_db_id=42,
        client_name="client-key",
        config='{"sub_token": "secret-token"}',
    )
    assert not _hysteria_client_id_matches(
        "hysteria_other_42",
        client_db_id=42,
        client_name="client-key",
        config='{"sub_token": "secret-token"}',
        tg_username="@sample_user",
    )


def test_extract_host_from_hysteria_online_addr():
    assert _extract_host_from_addr("203.0.113.10:54321") == "203.0.113.10"
    assert _extract_host_from_addr("[2001:db8::1]:54321") == "2001:db8::1"
    assert _extract_host_from_addr("2001:db8::1") == "2001:db8::1"


def _mock_active_happ_launcher(monkeypatch):
    class ActiveOwner:
        async def __aenter__(self): return self
        async def __aexit__(self, *_args): pass
        async def execute(self, query, args):
            assert "FROM tg_users WHERE sub_token" in query
            return SingleRowCursor(("premium", None, None, "pro"))
    monkeypatch.setattr(subscription_routes.db, "connect", lambda: ActiveOwner())


@pytest.mark.asyncio
async def test_happ_launcher_uses_direct_custom_scheme_after_explicit_tap(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    _mock_active_happ_launcher(monkeypatch)

    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/tok/add",
        "query_string": b"",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "tok"},
    })

    assert _is_browser_request(request)
    assert _subscription_url_for_request(request, "tok") == "https://deytt.space/sub/token/tok?format=hysteria"
    assert _subscription_url_for_request(request, "tok", fmt="") == "https://deytt.space/sub/token/tok"
    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/sub/token/{token}/add"
    )
    response = await endpoint("tok", request)
    body = response.body.decode("utf-8")
    assert "добавить конфигурацию" in body
    assert "скрытые настройки" not in body
    assert "crypt5" not in body
    assert 'href="happ://add/https://deytt.space/sub/token/tok"' in body
    assert 'value="https://deytt.space/sub/token/tok"' in body
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_happ_launcher_fallback_when_deep_link_unavailable(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    _mock_active_happ_launcher(monkeypatch)
    create_link = AsyncMock(side_effect=RuntimeError("deep link unavailable"))
    monkeypatch.setattr(subscription_routes, "_create_happ_deep_link", create_link)

    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/tok/add",
        "query_string": b"",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "tok"},
    })

    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/sub/token/{token}/add"
    )
    response = await endpoint("tok", request)
    body = response.body.decode("utf-8")
    assert response.status_code == 200
    assert 'value="https://deytt.space/sub/token/tok"' in body


@pytest.mark.asyncio
@pytest.mark.parametrize("query", [b"", b"format=hysteria", b"format=text", b"format=singbox"])
async def test_subscription_browser_request_always_renders_stub_even_with_format(monkeypatch, query):
    app = FastAPI()
    subscription_routes.register(app)
    _mock_active_happ_launcher(monkeypatch)

    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/tok",
        "query_string": query,
        "headers": [
            (b"host", b"deytt.space"),
            (b"accept", b"text/html,application/xhtml+xml"),
            (b"user-agent", b"Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"),
        ],
        "scheme": "https",
        "server": ("deytt.space", 443),
        "client": ("198.51.100.10", 12345),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "tok"},
    })

    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/sub/token/{token}"
    )
    response = await endpoint("tok", request)
    body = response.body.decode("utf-8")
    assert response.status_code == 200
    assert "happ." in body
    assert "vless://" not in body
    assert "trojan://" not in body
    assert "hy2://" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize("ua", [b"curl/8.5.0", b"python-requests/2.32.0", b"TelegramBot (like TwitterBot)", b""])
async def test_subscription_blocks_non_vpn_http_clients_with_stub(monkeypatch, ua):
    app = FastAPI()
    subscription_routes.register(app)
    _mock_active_happ_launcher(monkeypatch)

    headers = [(b"host", b"deytt.space"), (b"accept", b"*/*")]
    if ua:
        headers.append((b"user-agent", ua))
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/tok",
        "query_string": b"format=hysteria",
        "headers": headers,
        "scheme": "https",
        "server": ("deytt.space", 443),
        "client": ("198.51.100.10", 12345),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "tok"},
    })

    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/sub/token/{token}"
    )
    response = await endpoint("tok", request)
    body = response.body.decode("utf-8")
    assert response.status_code == 403
    assert "Happ" in body
    assert "vless://" not in body
    assert "trojan://" not in body
    assert "hy2://" not in body


def test_subscription_allows_only_unproxied_local_loopback():
    assert subscription_routes._is_vpn_subscription_client(Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/tok",
        "query_string": b"format=hysteria",
        "headers": [(b"host", b"localhost:8000"), (b"user-agent", b"curl/8.5.0")],
        "scheme": "http",
        "server": ("localhost", 8000),
        "client": ("127.0.0.1", 55555),
    }))
    assert not subscription_routes._is_vpn_subscription_client(Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/tok",
        "query_string": b"format=hysteria",
        "headers": [
            (b"host", b"deytt.space"),
            (b"user-agent", b"curl/8.5.0"),
            (b"x-real-ip", b"198.51.100.10"),
        ],
        "scheme": "https",
        "server": ("deytt.space", 443),
        "client": ("127.0.0.1", 55555),
    }))


@pytest.mark.asyncio
async def test_amnezia_legacy_open_url_renders_direct_vpn_launcher(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    monkeypatch.setattr(
        subscription_routes,
        "_load_amnezia_config",
        AsyncMock(return_value={
            "status": "ready",
            "config": "[Interface]\nPrivateKey = key\n\n[Peer]\nEndpoint = vpn.example.com:51820",
            "port": 51820,
        }),
    )
    descriptions = []

    def convert_config(*args):
        descriptions.append(args[3] if len(args) > 3 else "deytt")
        return "vpn://container-bearing-payload"

    monkeypatch.setattr(
        subscription_routes.protocols, "awg_config_to_vpn_key", convert_config
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/amnezia/token/valid-token-value-123/open",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "valid-token-value-123"},
    })

    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}/open"
    )
    profile_name = "deytt./custom @example_user"
    response = await endpoint("valid-token-value-123", request, profile_name)
    body = response.body.decode("utf-8")

    assert response.status_code == 200
    assert 'href="vpn://container-bearing-payload"' in body
    assert "ErrorCode" not in body
    assert descriptions[-1] == profile_name

    instruction_request = Request({
        **request.scope,
        "path": "/amnezia/token/valid-token-value-123",
    })
    instruction_endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}"
    )
    instruction_response = await instruction_endpoint(
        "valid-token-value-123", instruction_request, profile_name
    )
    instruction_body = instruction_response.body.decode("utf-8")

    assert "вставьте её в приложении Amnezia" in instruction_body
    assert 'value="vpn://container-bearing-payload"' in instruction_body
    assert descriptions[-1] == f"S1 · {profile_name}"


@pytest.mark.asyncio
async def test_amnezia_open_url_uses_multi_server_bundle(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    state = {
        "status": "ready",
        "config": "legacy-config",
        "port": 51820,
        "configs": [
            {"config": "nl-config", "host": "nl.example.com", "port": 51820},
            {"config": "de-config", "host": "de.example.com", "port": 51820},
        ],
    }
    monkeypatch.setattr(
        subscription_routes, "_load_amnezia_config", AsyncMock(return_value=state)
    )
    bundle = Mock(return_value="vpn://multi-server-payload")
    monkeypatch.setattr(
        subscription_routes.protocols, "awg_configs_to_vpn_key", bundle
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/amnezia/token/valid-token-value-123/open",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "valid-token-value-123"},
    })
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}/open"
    )

    response = await endpoint("valid-token-value-123", request, "deytt./pro")

    assert response.status_code == 200
    assert 'href="vpn://multi-server-payload"' in response.body.decode("utf-8")
    bundle.assert_called_once()
    assert bundle.call_args.args[1] == "deytt./pro"
    assert [item["description"] for item in bundle.call_args.args[0]] == [
        "S1 · deytt./pro",
        "S2 · deytt./pro",
    ]


@pytest.mark.asyncio
async def test_amnezia_open_url_can_select_one_server(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    state = {
        "status": "ready",
        "config": "legacy-config",
        "port": 51820,
        "configs": [
            {"config": "nl-config", "host": "nl.example.com", "port": 51820},
            {"config": "de-config", "host": "de.example.com", "port": 51820},
        ],
    }
    loader = AsyncMock(return_value=state)
    monkeypatch.setattr(subscription_routes, "_load_amnezia_config", loader)
    converter = Mock(side_effect=lambda config, *_args: f"vpn://{config}")
    monkeypatch.setattr(
        subscription_routes.protocols, "awg_config_to_vpn_key", converter
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/amnezia/token/valid-token-value-123/open",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "valid-token-value-123"},
    })
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}/open"
    )

    response = await endpoint(
        "valid-token-value-123", request, "deytt", "2", 1
    )

    assert response.status_code == 200
    assert 'href="vpn://de-config"' in response.body.decode("utf-8")
    loader.assert_awaited_once_with("valid-token-value-123", version="2")
    converter.assert_called_once()
    assert converter.call_args.args[0] == "de-config"


@pytest.mark.asyncio
async def test_amnezia_install_page_shows_all_and_per_server_actions(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    state = {
        "status": "ready",
        "config": "legacy-config",
        "port": 51820,
        "configs": [
            {"config": "nl-config", "host": "nl.example.com", "port": 51820},
            {"config": "de-config", "host": "de.example.com", "port": 51820},
        ],
    }
    monkeypatch.setattr(
        subscription_routes, "_load_amnezia_config", AsyncMock(return_value=state)
    )
    monkeypatch.setattr(
        subscription_routes.protocols,
        "awg_configs_to_vpn_key",
        Mock(return_value="vpn://all-servers"),
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/amnezia/token/valid-token-value-123",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "valid-token-value-123"},
    })
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}"
    )

    response = await endpoint("valid-token-value-123", request)
    body = response.body.decode("utf-8")

    assert response.status_code == 200
    assert "добавить все доступные серверы" not in body
    assert body.count("если добавляете вручную") == 2
    assert body.count("вставьте её в приложении Amnezia") == 2
    assert "server_id=server-1" in body
    assert "server_id=server-2" in body


def test_amnezia_server_manifest_contains_labels_without_configs(monkeypatch):
    monkeypatch.setattr(
        subscription_routes.settings,
        "awg31_servers_json",
        json.dumps([
            {"id": "nl", "short_label": "NL", "label": "Нидерланды", "host": "nl.example.com", "port": 443},
            {"id": "de", "short_label": "DE", "label": "Германия", "host": "de.example.com", "port": 8443},
        ]),
    )
    configs = [
        {"config": "secret-nl", "host": "nl.example.com", "port": 443},
        {"config": "secret-de", "host": "de.example.com", "port": 8443},
    ]

    manifest = subscription_routes._amnezia_server_manifest(configs, "31")

    assert manifest == [
        {"id": "nl", "label": "Нидерланды", "short_label": "NL"},
        {"id": "de", "label": "Германия", "short_label": "DE"},
    ]
    assert "secret-nl" not in json.dumps(manifest)


@pytest.mark.asyncio
async def test_amnezia_install_page_renders_server_dialogs_for_awg15(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    state = {
        "status": "ready",
        "config": "legacy-config",
        "port": 51820,
        "configs": [
            {"config": "nl-config", "host": "nl.example.com", "port": 51820},
            {"config": "de-config", "host": "de.example.com", "port": 51821},
        ],
    }
    monkeypatch.setattr(
        subscription_routes, "_load_amnezia_config", AsyncMock(return_value=state)
    )
    monkeypatch.setattr(
        subscription_routes.settings,
        "awg15_servers_json",
        json.dumps([
            {"id": "nl", "short_label": "NL", "label": "Нидерланды", "host": "nl.example.com", "port": 51820},
            {"id": "de", "short_label": "DE", "label": "Германия", "host": "de.example.com", "port": 51821},
        ], ensure_ascii=False),
    )
    monkeypatch.setattr(
        subscription_routes.protocols,
        "awg_configs_to_vpn_key",
        Mock(return_value="vpn://all-servers"),
    )
    monkeypatch.setattr(
        subscription_routes.protocols,
        "awg_config_to_vpn_key",
        Mock(side_effect=lambda *args: f"vpn://{args[0]}"),
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/amnezia/token/valid-token-value-123",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "valid-token-value-123"},
    })
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}"
    )

    response = await endpoint("valid-token-value-123", request, version="15")
    body = response.body.decode("utf-8")

    assert response.status_code == 200
    assert 'data-dialog-open="server-dialog-nl"' in body
    assert 'data-dialog-open="server-dialog-de"' in body
    assert body.count("открыть в Amnezia") == 2
    assert body.count('type="button" data-copy-url') == 2
    assert "version=15" in body


@pytest.mark.asyncio
async def test_amnezia_beta_open_url_selects_versioned_config(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    state = {
        "status": "ready",
        "config": "beta-config",
        "port": 51823,
    }
    loader = AsyncMock(return_value=state)
    monkeypatch.setattr(subscription_routes, "_load_amnezia_config", loader)
    monkeypatch.setattr(
        subscription_routes.protocols,
        "awg_config_to_vpn_key",
        Mock(return_value="vpn://awg31-payload"),
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/amnezia/token/valid-token-value-123/open",
        "headers": [(b"host", b"vpn.example.com"), (b"accept", b"text/html")],
        "scheme": "https",
        "server": ("vpn.example.com", 443),
        "client": ("127.0.0.1", 1),
        "root_path": "",
        "app": app,
        "router": app.router,
        "path_params": {"token": "valid-token-value-123"},
    })
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/amnezia/token/{token}/open"
    )

    response = await endpoint(
        "valid-token-value-123", request, "deytt", "31"
    )

    assert response.status_code == 200
    assert 'href="vpn://awg31-payload"' in response.body.decode("utf-8")
    loader.assert_awaited_once_with("valid-token-value-123", version="31")


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


class FakeConnection:
    def __init__(self, owner=-17):
        self.owner = owner
        self.executed = []

    def transaction(self):
        return FakeTransaction()

    async def fetchrow(self, query, *args):
        if "FROM tg_users" in query:
            return {"tg_id": args[0], "sub_token": None}
        if "FROM clients WHERE id=" in query:
            return {
                "id": args[0],
                "name": "existing-hysteria",
                "type": "hysteria",
                "config": json.dumps({"sub_token": "existing-token"}),
                "tg_id": self.owner,
            }
        if "SELECT config FROM clients" in query:
            return None
        raise AssertionError(query)

    async def execute(self, query, *args):
        self.executed.append((" ".join(query.split()), args))


class FakeDatabaseContext:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


class EmptyCursor:
    async def fetchone(self):
        return None


class HysteriaDatabaseContext:
    def __init__(self):
        self.queries = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, query, args=None):
        self.queries.append(" ".join(query.split()))
        return EmptyCursor()


class SingleRowCursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class MultiClientAuthDatabaseContext:
    def __init__(self):
        self.queries = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, query, args=None):
        compact_query = " ".join(query.split())
        self.queries.append(compact_query)
        if "FROM tg_users u" in compact_query:
            return EmptyCursor()
        if "FROM clients c" in compact_query and "c.type IN ('hysteria', 'multi')" in compact_query:
            return SingleRowCursor((77, "multi-key", None))
        raise AssertionError(query)


def make_json_request(payload):
    body = json.dumps(payload).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request({
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(b"x-csrf-token", b"csrf")],
    }, receive)


@pytest.mark.asyncio
async def test_add_client_creates_wireguard_key_on_standard_awg_port(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/client/add"
    )

    context = AsyncMock()
    context.__aenter__.return_value = context
    pubkey = "A" * 43 + "="
    generate = AsyncMock(return_value=("[Interface]", pubkey, "10.8.0.2"))
    add_peer = AsyncMock(return_value=True)
    validate = AsyncMock()
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(
        routers.db,
        "get_session",
        lambda request: {"csrf": "csrf", "role": "admin"},
    )
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(client_mutations, "get_client_ip", lambda request: "127.0.0.1")
    monkeypatch.setattr(client_mutations, "check_rate_limit", lambda *args: True)
    monkeypatch.setattr(client_mutations.protocols, "generate_amneziawg", generate)
    monkeypatch.setattr(client_mutations.protocols, "add_awg_peer", add_peer)
    monkeypatch.setattr(
        client_mutations.protocols, "validate_standard_awg_for_issue", validate
    )
    monkeypatch.setattr(client_mutations, "trigger_xray_sync", lambda: None)

    response = await endpoint(
        make_json_request({}),
        name="test-key",
        client_type="wireguard",
        profile_id="",
        csrf_token="csrf",
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/clients?success=1"
    generate.assert_awaited_once_with("test-key", context, profile_id=None)
    add_peer.assert_awaited_once_with(pubkey, "10.8.0.2", port=STANDARD_AWG_PORT)
    validate.assert_awaited_once_with("[Interface]", pubkey)
    assert "INSERT INTO clients" in context.execute.await_args.args[0]
    context.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_attach_hysteria_moves_token_and_owner(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/api/users/{tg_id}/attach-client"
    )
    conn = FakeConnection()
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(
        routers.db,
        "get_session",
        lambda request: {
            "csrf": "csrf", "user_id": 1, "role": "admin", "mfa_verified": True
        },
    )
    monkeypatch.setattr(routers.db, "connect", lambda: FakeDatabaseContext(conn))
    monkeypatch.setattr(user_detail_routes, "trigger_xray_sync", lambda: None)

    response = await endpoint(123, make_json_request({"client_id": 7}))

    assert response.status_code == 200
    statements = "\n".join(query for query, _ in conn.executed)
    assert "UPDATE tg_users SET sub_token=NULL" in statements
    assert "UPDATE tg_users SET sub_token=$1" in statements
    assert "UPDATE clients SET tg_id=$1" in statements


@pytest.mark.asyncio
async def test_attach_rejects_key_owned_by_another_user(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/api/users/{tg_id}/attach-client"
    )
    conn = FakeConnection(owner=999)
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(
        routers.db,
        "get_session",
        lambda request: {
            "csrf": "csrf", "user_id": 1, "role": "admin", "mfa_verified": True
        },
    )
    monkeypatch.setattr(routers.db, "connect", lambda: FakeDatabaseContext(conn))

    response = await endpoint(123, make_json_request({"client_id": 7}))

    assert response.status_code == 409
    assert conn.executed == []


@pytest.mark.asyncio
async def test_hysteria_auth_accepts_any_active_client_for_subscription_token(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/api/hysteria-auth"
    )
    context = HysteriaDatabaseContext()
    monkeypatch.setattr(routers.db, "connect", lambda: context)

    response = await endpoint(make_json_request({"auth": "token12345", "addr": "client"}))

    assert json.loads(response.body) == {"ok": False, "error": "invalid token"}
    assert "JOIN clients c ON c.tg_id = u.tg_id" in context.queries[0]
    assert "c.is_active=1" in context.queries[0]
    assert "ORDER BY CASE WHEN c.type='hysteria'" in context.queries[0]


@pytest.mark.asyncio
async def test_hysteria_auth_accepts_multi_client_config_token(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/api/hysteria-auth"
    )
    context = MultiClientAuthDatabaseContext()
    monkeypatch.setattr(routers.db, "connect", lambda: context)

    response = await endpoint(make_json_request({"auth": "multi-token", "addr": "client"}))

    assert json.loads(response.body) == {"ok": True, "id": "hysteria_multi-key_77"}
    assert "type IN ('hysteria', 'multi')" in context.queries[1]


@pytest.mark.asyncio
async def test_hysteria_auth_rejects_json_key_name_and_stale_owner_tokens(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/api/hysteria-auth"
    )

    class B1TestDatabaseContext:
        def __init__(self):
            self.queries = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def execute(self, query, args=None):
            compact_query = " ".join(query.split())
            self.queries.append((compact_query, args))
            if "FROM tg_users u" in compact_query:
                return EmptyCursor()
            if "FROM clients c" in compact_query:
                # c.id, c.name, c.tg_id, u.access_type, u.blocked_at, u.subscription_expires_at,
                # u.subscription_tariff_code, u.sub_token, c.config
                return SingleRowCursor((
                    77, "client-name", 123, "premium", None, "2099-01-01 00:00:00", "base",
                    "current_user_token",
                    json.dumps({"sub_token": "real_secret", "hysteria_sub_url": "https://..."}),
                ))
            raise AssertionError(query)

    context = B1TestDatabaseContext()
    monkeypatch.setattr(routers.db, "connect", lambda: context)

    # 1. Reject JSON key name "sub_token"
    res1 = await endpoint(make_json_request({"auth": "sub_token", "addr": "client"}))
    assert json.loads(res1.body) == {"ok": False, "error": "invalid token"}

    # 2. Reject quoted strings / other JSON keys
    res2 = await endpoint(make_json_request({"auth": "hysteria_sub_url", "addr": "client"}))
    assert json.loads(res2.body) == {"ok": False, "error": "invalid token"}

    # 3. Reject stale owner token ("real_secret" in c.config != "current_user_token" in tg_users)
    res3 = await endpoint(make_json_request({"auth": "real_secret", "addr": "client"}))
    assert json.loads(res3.body) == {"ok": False, "error": "invalid token"}


@pytest.mark.asyncio
async def test_ops_xray_sync_requires_csrf_and_triggers_sync(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/api/ops/xray-sync"
    )
    calls = []
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(
        routers.db,
        "get_session",
        lambda request: {
            "csrf": "csrf", "user_id": 1, "role": "admin", "mfa_verified": True
        },
    )
    monkeypatch.setattr(operation_routes, "trigger_xray_sync", lambda: calls.append("sync") or True)

    response = await endpoint(make_json_request({}))

    assert response.status_code == 200
    assert json.loads(response.body) == {"message": "синхронизация запущена"}
    assert calls == ["sync"]


class LogsCursor:
    def __init__(self, rows):
        self.rows = rows

    async def fetchone(self):
        return self.rows[0] if self.rows else None

    async def fetchall(self):
        return self.rows


class LogsDatabaseContext:
    def __init__(self, total_count=0, logs=None):
        self.calls = []
        self.total_count = total_count
        self.logs = logs or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, query, args=()):
        self.calls.append((query, args))
        if query.startswith("SELECT COUNT(*) FROM user_actions a"):
            return LogsCursor([(self.total_count,)])
        if "SELECT DISTINCT" in query:
            return LogsCursor([])
        if "COUNT(*)" in query:
            return LogsCursor([])
        return LogsCursor(self.logs)


class UserExportDatabaseContext:
    def __init__(self, users, clients=()):
        self.calls = []
        self.users = users
        self.clients = clients

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, query, args=()):
        self.calls.append((query, args))
        return LogsCursor(self.users if query.startswith("SELECT u.tg_id") else self.clients)


class RenewalsDatabaseContext:
    def __init__(self, total_count=0, rows=None):
        self.calls = []
        self.total_count = total_count
        self.rows = rows or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, query, args=()):
        self.calls.append((query, args))
        if query.startswith("SELECT COUNT(*)"):
            return LogsCursor([(self.total_count,)])
        return LogsCursor(self.rows)


class DashboardDatabaseContext:
    def __init__(self, expiring_count=0):
        self.calls = []
        self.expiring_count = expiring_count

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, query, args=()):
        self.calls.append((query, args))
        if "FROM tg_users u" in query:
            return LogsCursor([(self.expiring_count,)])
        if query.startswith("SELECT COUNT(*) FROM tg_users"):
            return LogsCursor([(10,)])
        if query.startswith("SELECT COUNT(*) FROM clients"):
            return LogsCursor([(4,)])
        if query.startswith("SELECT COUNT(*) FROM servers"):
            return LogsCursor([(3,)])
        if "COUNT(*) FILTER" in query:
            return LogsCursor([(5, 4, 1)])
        return LogsCursor([])


@pytest.mark.asyncio
async def test_logs_uses_datetime_cutoff_for_postgresql(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/admin/logs"
    )
    context = LogsDatabaseContext()
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(
        routers.templates,
        "TemplateResponse",
        lambda request, name, context: Response(status_code=200),
    )

    response = await endpoint(make_json_request({}), days=7)

    assert response.status_code == 200
    query, args = context.calls[0]
    assert "timestamp >= $1" in query
    assert isinstance(args[0], datetime)


@pytest.mark.asyncio
async def test_logs_paginates_filtered_results_and_clamps_page(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/admin/logs"
    )
    context = LogsDatabaseContext(total_count=51)
    rendered = {}
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(
        routers.templates,
        "TemplateResponse",
        lambda request, name, context: rendered.update(context) or Response(status_code=200),
    )

    response = await endpoint(
        make_json_request({}), tg_id=1234, action="start", days=30, page=999
    )

    assert response.status_code == 200
    count_query, count_args = context.calls[0]
    page_query, page_args = context.calls[1]
    assert "a.tg_id = $1" in count_query
    assert "a.action_type = $2" in count_query
    assert isinstance(count_args[2], datetime)
    assert "ORDER BY a.timestamp DESC, a.id DESC LIMIT $4 OFFSET $5" in page_query
    assert page_args[:2] == (1234, "start")
    assert page_args[-2:] == (50, 50)
    assert rendered["total_count"] == 51
    assert rendered["page"] == 2
    assert rendered["total_pages"] == 2
    assert "tg_id=1234" in rendered["previous_page_url"]
    assert "action=start" in rendered["previous_page_url"]
    assert rendered["next_page_url"] is None


@pytest.mark.asyncio
async def test_logs_csv_export_keeps_filters_and_neutralizes_formulas(monkeypatch):
    import csv
    import io

    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/logs/export.csv"
    )
    context = LogsDatabaseContext(logs=[(42, "=alice", "payment", "=1+1", datetime(2026, 11, 2))])
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)

    response = await endpoint(make_json_request({}), tg_id=42, action="payment", days=30)

    assert response.status_code == 200
    query, args = context.calls[0]
    assert "a.tg_id = $1" in query and "a.action_type = $2" in query
    assert "NOT (a.action_type = 'callback'" in query
    assert args[:2] == (42, "payment") and isinstance(args[2], datetime)
    rows = list(csv.reader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert rows[1][:4] == ["42", "'=alice", "payment", "'=1+1"]


@pytest.mark.asyncio
async def test_users_csv_export_searches_and_filters_active_access(monkeypatch):
    import csv
    import io

    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/users/export.csv"
    )
    context = UserExportDatabaseContext([
        (42, "=alice", "Alice", None, "user", "premium", None, datetime(2026, 11, 1), None),
    ])
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)

    response = await endpoint(make_json_request({}), q="@Alice", status="has_access")

    assert response.status_code == 200
    query, args = context.calls[0]
    assert "CAST(u.tg_id AS TEXT) LIKE $1" in query
    assert "COALESCE(u.first_name, '') ILIKE $1" in query
    assert "u.access_type IN ('trial', 'premium')" in query
    assert args == ("%Alice%", 5001)
    rows = list(csv.reader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert rows[1] == ["42", "'=alice", "Alice", "user", "премиум", "активен", "2026-11-01 00:00:00", ""]


@pytest.mark.asyncio
async def test_users_csv_reports_unavailable_activity_filter(monkeypatch):
    import csv
    import io

    app = FastAPI()
    register_routes(app)
    endpoint = next(route.endpoint for route in iter_registered_routes(app) if route.path == "/admin/users/export.csv")
    context = UserExportDatabaseContext([])
    monkeypatch.setattr(routers.db, "check_auth", lambda _request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(routers.usage_tracker, "current_snapshot", AsyncMock(return_value=({}, False, None)))

    response = await endpoint(make_json_request({}), status="online")

    rows = list(csv.reader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert rows[1] == ["Фильтр активности недоступен: нет свежего среза данных."]


@pytest.mark.asyncio
async def test_renewals_page_filters_active_expiring_users_and_clamps_page(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/renewals"
    )
    context = RenewalsDatabaseContext(
        total_count=51,
        rows=[(42, "alice", "Alice", "premium", datetime(2026, 11, 8, 12, 30))],
    )
    rendered = {}
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(
        routers.templates,
        "TemplateResponse",
        lambda request, name, context: rendered.update(context) or Response(status_code=200),
    )

    response = await endpoint(make_json_request({}), days=14, q="@Alice", page=999)

    assert response.status_code == 200
    count_query, count_args = context.calls[0]
    page_query, page_args = context.calls[1]
    assert "u.blocked_at IS NULL" in count_query
    assert "u.access_type IN ('trial', 'premium')" in count_query
    assert "u.subscription_expires_at > CURRENT_TIMESTAMP" in count_query
    assert "CAST(u.tg_id AS TEXT) LIKE $2" in count_query
    assert count_args == (14, "%Alice%")
    assert "ORDER BY u.subscription_expires_at ASC, u.tg_id ASC LIMIT $3 OFFSET $4" in page_query
    assert page_args == (14, "%Alice%", 50, 50)
    assert rendered["total_count"] == 51 and rendered["page"] == 2
    assert rendered["renewals"][0]["expires_iso"] == "2026-11-08T12:30:00"
    assert "days=14" in rendered["previous_page_url"]
    assert rendered["next_page_url"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("usage_available", [True, False])
async def test_dashboard_shows_count_of_expiring_active_subscriptions(monkeypatch, usage_available):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/dashboard"
    )
    context = DashboardDatabaseContext(expiring_count=3)
    sampled_at = datetime.now().astimezone()
    rendered = {}
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(
        routers.usage_tracker,
        "current_snapshot",
        AsyncMock(return_value=({}, usage_available, sampled_at)),
    )
    monkeypatch.setattr(routers.usage_tracker, "last_snapshot_at", datetime(2000, 1, 1))
    monkeypatch.setattr(
        routers.templates,
        "TemplateResponse",
        lambda request, name, context: rendered.update(context) or Response(status_code=200),
    )

    response = await endpoint(make_json_request({}))

    assert response.status_code == 200
    renewal_query, renewal_args = next(
        (query, args) for query, args in context.calls if "FROM tg_users u" in query
    )
    assert "u.blocked_at IS NULL" in renewal_query
    assert "u.subscription_expires_at > CURRENT_TIMESTAMP" in renewal_query
    assert renewal_args == (7,)
    assert rendered["expiring_subscriptions"] == 3
    assert rendered["usage_available"] is usage_available
    assert rendered["usage_sampled_at"] == sampled_at.isoformat()
    if not usage_available:
        assert rendered["top_clients"] == []


def test_recent_activity_table_has_keyboard_scroll_region():
    root = Path(__file__).parents[1]
    template = (root / "templates" / "dashboard.html").read_text(encoding="utf-8")
    stylesheet = (root / "static" / "css" / "dashboard-v5.css").read_text(encoding="utf-8")

    assert 'class="sessions-table" id="recentActivityTable" tabindex="0" role="region" aria-label="доступы с недавней активностью"' in template
    assert ".sessions-table:focus-visible" in stylesheet


@pytest.mark.asyncio
@pytest.mark.parametrize("snapshot_fresh", [True, False])
async def test_dashboard_stats_hides_stale_activity(monkeypatch, snapshot_fresh):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/api/dashboard/stats"
    )
    context = DashboardDatabaseContext()
    sampled_at = datetime.now().astimezone()
    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    monkeypatch.setattr(
        routers.usage_tracker,
        "current_snapshot",
        AsyncMock(return_value=({1: {"online": True}}, snapshot_fresh, sampled_at)),
    )
    monkeypatch.setattr(routers.usage_tracker, "last_snapshot_at", datetime(2000, 1, 1))

    data = await endpoint(make_json_request({}))

    assert data["usage_available"] is snapshot_fresh
    assert data["active_now"] == (1 if snapshot_fresh else None)
    assert data["usage_sampled_at"] == sampled_at.isoformat()


@pytest.mark.asyncio
async def test_renewals_csv_requires_auth_and_neutralizes_formulas(monkeypatch):
    import csv
    import io

    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint for route in iter_registered_routes(app)
        if route.path == "/admin/renewals/export.csv"
    )
    context = RenewalsDatabaseContext(
        rows=[(42, "=alice", "Alice", "premium", datetime(2026, 11, 8, 12, 30))],
    )
    monkeypatch.setattr(routers.db, "check_auth", lambda request: False)
    denied = await endpoint(make_json_request({}), days=30, q="alice")
    assert denied.status_code == 401

    monkeypatch.setattr(routers.db, "check_auth", lambda request: True)
    monkeypatch.setattr(routers.db, "connect", lambda: context)
    response = await endpoint(make_json_request({}), days=30, q="alice")

    assert response.status_code == 200
    query, args = context.calls[0]
    assert "u.subscription_expires_at <= CURRENT_TIMESTAMP + ($1::integer * INTERVAL '1 day')" in query
    assert args == (30, "%alice%")
    rows = list(csv.reader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert rows[1] == ["42", "'=alice", "Alice", "премиум", "2026-11-08 12:30:00"]


@pytest.mark.asyncio
async def test_remove_awg_peer_removes_remote_catalog_peer_over_ssh(monkeypatch):
    from app._protocols import awg as awg_module
    from app.protocols import protocols

    pubkey = "D" * 43 + "="
    remote_catalog = json.dumps([{
        "id": "de",
        "host": "de.example.com",
        "port": 51823,
        "interface": "awg3",
        "conf": "/etc/amnezia/amneziawg/awg3.conf",
        "ssh_host": "de.example.com",
        "ssh_port": 2200,
        "ssh_user": "root",
        "ssh_key": "/home/deploy/.ssh/de-awg",
        "known_hosts": "/home/deploy/.ssh/known_hosts",
    }])
    monkeypatch.setattr(awg_module.settings, "awg31_servers_json", remote_catalog)
    calls = []

    async def fake_run_cmd(*args, input_data=None):
        calls.append((args, input_data))
        if "cat --" in args[-1]:
            return (
                "[Interface]\nAddress = 10.8.3.1/24\n\n"
                f"[Peer]\nPublicKey = {pubkey}\nAllowedIPs = 10.8.3.2/32\n"
            )
        return ""

    monkeypatch.setattr(protocols, "_run_cmd", fake_run_cmd)

    assert await protocols.remove_awg_peer(pubkey, port=51823, host="de.example.com")
    assert len(calls) == 3
    assert "StrictHostKeyChecking=yes" in calls[0][0]
    assert f"set awg3 peer {pubkey} remove" in calls[0][0][-1]
    assert b"PublicKey =" not in (calls[2][1] or b"")


@pytest.mark.asyncio
async def test_session_repository_hashes_tokens_in_storage_and_supports_logout():
    from app._database.repositories import SessionRepositoryMixin, _hash_session_token

    executed = []

    class FakeSessionPoolConn:
        async def execute(self, query, *args):
            executed.append((query, args))

    class FakeSessionPoolAcquire:
        async def __aenter__(self):
            return FakeSessionPoolConn()

        async def __aexit__(self, *args):
            return None

    class FakeSessionPool:
        def acquire(self):
            return FakeSessionPoolAcquire()

    class DummyRepo(SessionRepositoryMixin):
        def __init__(self):
            self._sessions = {}
            self._pool = FakeSessionPool()

    repo = DummyRepo()
    raw_token = await repo.create_session(1, role="admin")
    hashed_token = _hash_session_token(raw_token)

    assert raw_token not in repo._sessions
    assert hashed_token in repo._sessions
    assert executed[0][1][0] == hashed_token

    req = Request({
        "type": "http",
        "method": "GET",
        "path": "/clients",
        "headers": [(b"cookie", f"session_token={raw_token}".encode("utf-8"))],
    })
    sess = repo.get_session(req)
    assert sess is not None
    assert sess["role"] == "admin"

    # Verify B2: stored verifier replay MUST be rejected
    digest_req = Request({
        "type": "http",
        "method": "GET",
        "path": "/clients",
        "headers": [(b"cookie", f"session_token={hashed_token}".encode("utf-8"))],
    })
    assert repo.get_session(digest_req) is None

    await repo.delete_session(raw_token)
    assert repo.get_session(req) is None


@pytest.mark.asyncio
async def test_logout_rejects_cross_site_and_bad_csrf_without_deleting_session(monkeypatch):
    app = FastAPI()
    register_routes(app)
    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/admin/logout" and "POST" in getattr(route, "methods", set())
    )
    deleted = []

    async def fake_delete_session(token):
        deleted.append(token)

    monkeypatch.setattr(routers.db, "delete_session", fake_delete_session)
    monkeypatch.setattr(
        routers.db,
        "get_session",
        lambda request: {"csrf": "expected-csrf", "user_id": 1, "role": "admin"},
    )

    cross_site_req = Request({
        "type": "http",
        "method": "GET",
        "path": "/logout",
        "headers": [
            (b"cookie", b"session_token=tok-1"),
            (b"sec-fetch-site", b"cross-site"),
        ],
    })
    await endpoint(cross_site_req)
    assert deleted == []

    bad_csrf_req = Request({
        "type": "http",
        "method": "POST",
        "path": "/logout",
        "headers": [(b"cookie", b"session_token=tok-1")],
    })
    await endpoint(bad_csrf_req, csrf_token="wrong-csrf")
    assert deleted == []

    good_csrf_req = Request({
        "type": "http",
        "method": "POST",
        "path": "/logout",
        "headers": [(b"cookie", b"session_token=tok-1")],
    })
    await endpoint(good_csrf_req, csrf_token="expected-csrf")
    assert deleted == ["tok-1"]


@pytest.mark.asyncio
async def test_subscription_by_token_fallback_rejects_rotated_owner_token(monkeypatch):
    app = FastAPI()
    subscription_routes.register(app)
    endpoint = next(
        route.endpoint
        for route in iter_registered_routes(app)
        if route.path == "/sub/token/{token}"
    )

    class FallbackContext:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def execute(self, query, args=()):
            compact = " ".join(query.split())
            if "FROM tg_users WHERE sub_token=?" in compact:
                return EmptyCursor()
            if "FROM clients WHERE is_active=1 AND config LIKE ?" in compact:
                return SingleRowCursor((
                    10,
                    "buyer",
                    json.dumps({"sub_token": "old-rotated-token"}),
                    "multi",
                    555,
                ))
            if "FROM tg_users WHERE tg_id=?" in compact:
                return SingleRowCursor((
                    "premium",
                    None,
                    None,
                    1,
                    "pro",
                    0,
                    "new-current-token",
                ))
            raise AssertionError(compact)

    monkeypatch.setattr(subscription_routes.db, "connect", lambda: FallbackContext())
    req = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub/token/old-rotated-token",
        "query_string": b"format=hysteria",
        "headers": [(b"user-agent", b"Happ/1.0")],
    })
    resp = await endpoint("old-rotated-token", req)
    assert resp.status_code == 404



