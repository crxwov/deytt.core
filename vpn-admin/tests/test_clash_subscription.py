"""Tests for FlClash / FlClashX / Mihomo YAML subscription generation and routing."""

import base64
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
import yaml
from fastapi import FastAPI
from starlette.requests import Request

from app._protocols.subscriptions.clash import CLASH_GROUP_AUTO, CLASH_GROUP_MAIN
from app.direct_domains import DIRECT_BYPASS_DOMAINS
from app.protocols import protocols
from app.routers import subscriptions


class _Cursor:
    def __init__(self, cursor):
        self.cursor = cursor

    async def fetchone(self):
        return self.cursor.fetchone()

    async def fetchall(self):
        return self.cursor.fetchall()


class _Database:
    def __init__(
        self,
        *,
        access="premium",
        blocked=None,
        tariff="custom_3_1",
        expired=False,
        device_limit=None,
        admin_client_token=None,
    ):
        self.conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
        self.expiry = datetime.utcnow() + timedelta(days=-1 if expired else 10)
        self.conn.executescript(
            """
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
            CREATE TABLE happ_devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER,
                hwid TEXT,
                blocked_at TIMESTAMP
            );
            """
        )
        if admin_client_token:
            self.conn.execute(
                "INSERT INTO clients VALUES (?, ?, ?, ?, ?, ?)",
                (10, "laptop", None, 1, "hysteria", json.dumps({"sub_token": admin_client_token})),
            )
        else:
            self.conn.execute(
                "INSERT INTO tg_users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (123, "test_user", "test-token", access, blocked, self.expiry, device_limit, tariff, 0),
            )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def execute(self, query, args=()):
        return _Cursor(self.conn.execute(query, args))

    @asynccontextmanager
    async def transaction(self):
        yield self


def _endpoint(module, path):
    app = FastAPI()
    module.register(app)
    return next(route.endpoint for route in app.routes if route.path == path)


def _sample_uris():
    lte_extra = json.dumps(
        {
            "uplinkHTTPMethod": "GET",
            "uplinkDataPlacement": "header",
            "uplinkDataKey": "data",
            "noSSEHeader": True,
        },
        separators=(",", ":"),
    )
    return [
        f"vless://11111111-1111-4111-8111-111111111111@auto.example.com:443?type=xhttp&security=tls&encryption=none&sni=auto.example.com&host=auto.example.com&alpn=h2&fp=firefox&path=%2Fapi%2Fv2%2Fstream-events&mode=auto#%F0%9F%87%AA%F0%9F%87%BA%20%D0%B0%D0%B2%D1%82%D0%BE%D0%BF%D0%BE%D0%B4%D0%B1%D0%BE%D1%80%20%E2%80%A2%20xhttp",
        f"vless://11111111-1111-4111-8111-111111111111@lte.example.com:443?type=xhttp&security=tls&sni=lte.example.com&host=lte.example.com&path=%2Fassets%2Fstream%2F&mode=packet-up&extra={lte_extra}#%F0%9F%87%AA%F0%9F%87%BA%20lte%20%E2%80%A2%20%D0%B1%D0%B5%D0%BB%D1%8B%D0%B5%20%D1%81%D0%BF%D0%B8%D1%81%D0%BA%D0%B8",
        "vless://11111111-1111-4111-8111-111111111111@nl.example.com:443?type=ws&security=tls&sni=nl.example.com&host=nl.example.com&alpn=http%2F1.1&fp=ios&path=%2Fws#%F0%9F%87%B3%F0%9F%87%B1%20%5B%F0%9F%9B%B0%EF%B8%8F%5D%20%20nl%20%E2%80%A2%20ws%20%28stable%29",
        "trojan://tr-pass@nl.example.com:443?security=tls&type=ws&sni=tr-nl.example.com&host=tr-nl.example.com&path=%2Ftr&alpn=http%2F1.1&fp=ios#%F0%9F%87%B3%F0%9F%87%B1%20%5B%F0%9F%9B%B0%EF%B8%8F%5D%20%20nl%20%E2%80%A2%20trojan%20%28stable%29",
        "hy2://sub-tok@nl.example.com:8443?sni=nl.example.com&insecure=1&pinSHA256=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&obfs=salamander&obfs-password=obfs-secret&port=8443,20000-50000&mportHopInt=30#%F0%9F%87%B3%F0%9F%87%B1%20%5B%E2%9A%A1%5D%20%20nl%20%E2%80%A2%20hysteria%20%28speed%29",
        "vless://11111111-1111-4111-8111-111111111111@ru.example.com:443?type=tcp&security=reality&sni=ru-mask.example.com&fp=firefox&pbk=pub-key-123&sid=ab12&flow=xtls-rprx-vision#%F0%9F%87%B7%F0%9F%87%BA%20%5B%E2%9A%A1%5D%20%20ru%20%E2%80%A2%20reality%20%28speed%29",
    ]


@pytest.fixture
def subscription_env(monkeypatch):
    databases = []

    def create(**kwargs):
        database = _Database(**kwargs)
        databases.append(database)
        monkeypatch.setattr(subscriptions.db, "connect", lambda: database)
        return database

    monkeypatch.setattr(subscriptions, "_happ_device_is_blocked", AsyncMock(return_value=False))
    monkeypatch.setattr(subscriptions, "_happ_device_is_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(subscriptions, "_record_happ_device", AsyncMock())
    monkeypatch.setattr(subscriptions, "_active_server_host_for_connection", AsyncMock(return_value="vpn.example"))
    monkeypatch.setattr(
        subscriptions,
        "_happ_userinfo_for_clients",
        AsyncMock(return_value="upload=10; download=20; total=0; expire=1799999999"),
    )
    monkeypatch.setattr(subscriptions.protocols, "get_profiles", AsyncMock(return_value=[{"protocol": "hysteria2"}]))
    monkeypatch.setattr(subscriptions.protocols, "generate_happ_country_uris", Mock(return_value=_sample_uris()))
    monkeypatch.setattr(subscriptions.protocols, "generate_happ_routing_profile", lambda: "happ://routing/onadd/abc")
    yield create
    for database in databases:
        database.conn.close()


def test_uri_to_clash_proxy_converts_all_supported_protocols():
    ws_proxy = protocols._uri_to_clash_proxy(
        "vless://uuid-1@nl.example.com:443?type=ws&security=tls&sni=sni.example&host=host.example&alpn=http%2F1.1&fp=ios&path=%2Fws#NL%20WS"
    )
    assert ws_proxy == {
        "name": "NL WS",
        "type": "vless",
        "server": "nl.example.com",
        "port": 443,
        "uuid": "uuid-1",
        "udp": True,
        "packet-encoding": "xudp",
        "tls": True,
        "servername": "sni.example",
        "client-fingerprint": "ios",
        "alpn": ["http/1.1"],
        "network": "ws",
        "ws-opts": {"path": "/ws", "headers": {"Host": "host.example"}},
    }

    xhttp_tls = protocols._uri_to_clash_proxy(
        "vless://uuid-2@de.example.com:443?type=xhttp&security=tls&sni=de.example.com&host=de.example.com&alpn=h2&fp=firefox&path=%2Fx&mode=auto#DE%20XHTTP"
    )
    assert xhttp_tls["network"] == "xhttp"
    assert xhttp_tls["tls"] is True
    assert xhttp_tls["xhttp-opts"] == {"path": "/x", "mode": "auto", "host": "de.example.com"}

    xhttp_reality = protocols._uri_to_clash_proxy(
        "vless://uuid-3@fi.example.com:443?type=xhttp&security=reality&sni=mask.example&pbk=pbk1&sid=sid1&fp=firefox&path=%2Fx&mode=packet-up#FI%20XHTTP"
    )
    assert xhttp_reality["tls"] is True
    assert xhttp_reality["network"] == "xhttp"
    assert xhttp_reality["reality-opts"] == {"public-key": "pbk1", "short-id": "sid1"}

    tcp_reality = protocols._uri_to_clash_proxy(
        "vless://uuid-4@it.example.com:443?type=tcp&security=reality&sni=mask.example&pbk=pbk2&sid=sid2&fp=firefox&flow=xtls-rprx-vision#IT%20REALITY"
    )
    assert tcp_reality["flow"] == "xtls-rprx-vision"
    assert tcp_reality["reality-opts"] == {"public-key": "pbk2", "short-id": "sid2"}
    assert "network" not in tcp_reality

    tcp_tls = protocols._uri_to_clash_proxy(
        "vless://uuid-5@us.example.com:443?type=tcp&security=tls&sni=us.example.com&fp=firefox&flow=xtls-rprx-vision#US%20TCP"
    )
    assert tcp_tls["tls"] is True
    assert tcp_tls["flow"] == "xtls-rprx-vision"

    trojan = protocols._uri_to_clash_proxy(
        "trojan://tr-secret@tr.example.com:443?security=tls&type=ws&sni=tr.example.com&host=tr.example.com&path=%2Ftr&alpn=http%2F1.1&fp=ios#TR%20WS"
    )
    assert trojan == {
        "name": "TR WS",
        "type": "trojan",
        "server": "tr.example.com",
        "port": 443,
        "password": "tr-secret",
        "udp": True,
        "sni": "tr.example.com",
        "client-fingerprint": "ios",
        "alpn": ["http/1.1"],
        "network": "ws",
        "ws-opts": {"path": "/tr", "headers": {"Host": "tr.example.com"}},
    }

    hy_pinned = protocols._uri_to_clash_proxy(
        "hy2://user:pass@hy.example.com:8443?sni=hy.example.com&insecure=1&pinSHA256=deadbeef&obfs=salamander&obfs-password=opass&port=8443,20000-50000&mportHopInt=30#HY%20PIN"
    )
    assert hy_pinned["type"] == "hysteria2"
    assert hy_pinned["password"] == "user:pass"
    assert hy_pinned["ports"] == "8443,20000-50000"
    assert hy_pinned["hop-interval"] == 30
    assert hy_pinned["obfs"] == "salamander"
    assert hy_pinned["obfs-password"] == "opass"
    assert hy_pinned["fingerprint"] == "deadbeef"
    assert "skip-cert-verify" not in hy_pinned

    hy_insecure = protocols._uri_to_clash_proxy(
        "hysteria2://secret@hy2.example.com:8443?sni=hy2.example.com&insecure=1#HY%20INSECURE"
    )
    assert hy_insecure["skip-cert-verify"] is True
    assert "fingerprint" not in hy_insecure
    assert "ports" not in hy_insecure


def test_uri_to_clash_proxy_skips_xray_only_lte_and_deduplicates_names():
    uris = _sample_uris()
    uris.append(uris[0])  # duplicate name
    rendered = protocols.generate_clash_subscription(uris)
    parsed = yaml.safe_load(rendered)

    names = [proxy["name"] for proxy in parsed["proxies"]]
    assert not any("lte" in name.lower() for name in names)
    assert len(names) == len(set(names))
    assert "🇪🇺 автоподбор • xhttp (2)" in names


def test_generate_clash_subscription_builds_russia_safe_mihomo_config():
    rendered = protocols.generate_clash_subscription(_sample_uris())
    parsed = yaml.safe_load(rendered)

    assert parsed["mode"] == "rule"
    assert parsed["ipv6"] is False

    dns = parsed["dns"]
    assert dns["respect-rules"] is True
    assert dns["enhanced-mode"] == "fake-ip"
    assert "77.88.8.8" in dns["default-nameserver"]
    assert "https://common.dot.dns.yandex.net/dns-query" in dns["proxy-server-nameserver"]
    assert "https://common.dot.dns.yandex.net/dns-query" in dns["direct-nameserver"]

    groups = {group["name"]: group for group in parsed["proxy-groups"]}
    assert groups[CLASH_GROUP_MAIN]["type"] == "select"
    assert groups[CLASH_GROUP_MAIN]["proxies"][0] == CLASH_GROUP_AUTO
    assert groups[CLASH_GROUP_MAIN]["proxies"][-1] == "DIRECT"
    assert groups[CLASH_GROUP_AUTO]["type"] == "url-test"
    assert groups[CLASH_GROUP_AUTO]["hidden"] is True
    assert not any("🇷🇺" in p for p in groups[CLASH_GROUP_AUTO]["proxies"])

    rules = parsed["rules"]
    assert "IP-CIDR,192.168.0.0/16,DIRECT,no-resolve" in rules
    assert "DOMAIN-SUFFIX,deytt.space,DIRECT" in rules
    assert "DOMAIN-SUFFIX,ru,DIRECT" in rules
    assert "DOMAIN-SUFFIX,xn--p1ai,DIRECT" in rules
    assert rules[-1] == f"MATCH,{CLASH_GROUP_MAIN}"
    assert not any(rule.startswith(("GEOIP,", "GEOSITE,")) for rule in rules)
    assert not any("t.me" in rule for rule in rules)
    assert any(
        domain in DIRECT_BYPASS_DOMAINS and f"DOMAIN-SUFFIX,{domain},DIRECT" in rules
        for domain in ("vk.com", "userapi.com")
    )


def test_generate_clash_subscription_falls_back_when_only_ru_present():
    ru_only = [_sample_uris()[-1]]
    parsed = yaml.safe_load(protocols.generate_clash_subscription(ru_only))
    auto_group = next(g for g in parsed["proxy-groups"] if g["name"] == CLASH_GROUP_AUTO)
    assert auto_group["proxies"] == [parsed["proxies"][0]["name"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("ua", ["FlClashX/0.2.0", "FlClash/v0.8.9", "clash.meta", "mihomo/1.19.34"])
@pytest.mark.parametrize("query", ["", "format=hysteria"])
async def test_subscription_endpoint_auto_serves_clash_yaml_for_flclash_clients(subscription_env, ua, query):
    subscription_env()
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token",
            "query_string": query.encode(),
            "headers": [(b"user-agent", ua.encode())],
        }
    )

    response = await _endpoint(subscriptions, "/sub/token/{token}")("test-token", request)

    assert response.status_code == 200
    assert response.media_type.startswith("text/yaml")
    assert "routing" not in response.headers
    assert response.headers["profile-title"].startswith("base64:")
    assert base64.b64decode(response.headers["profile-title"].split("base64:", 1)[1]).decode("utf-8") == "deytt. • @test_user"
    assert "upload=10; download=20" in response.headers["subscription-userinfo"]
    assert response.headers["announce"].startswith("base64:")

    parsed = yaml.safe_load(response.body.decode("utf-8"))
    assert len(parsed["proxies"]) == 5
    assert parsed["rules"][-1] == f"MATCH,{CLASH_GROUP_MAIN}"


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["clash", "mihomo"])
async def test_subscription_endpoint_supports_explicit_clash_formats(subscription_env, fmt):
    subscription_env()
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token",
            "query_string": f"format={fmt}".encode(),
            "headers": [(b"user-agent", b"Happ/4.8.0")],
        }
    )

    response = await _endpoint(subscriptions, "/sub/token/{token}")("test-token", request)
    assert response.status_code == 200
    assert response.media_type.startswith("text/yaml")
    parsed = yaml.safe_load(response.body.decode("utf-8"))
    assert parsed["proxies"]


@pytest.mark.asyncio
async def test_subscription_endpoint_keeps_browser_and_non_vpn_gates_for_clash(subscription_env):
    subscription_env()
    app = FastAPI()
    subscriptions.register(app)
    ep = next(route.endpoint for route in app.routes if route.path == "/sub/token/{token}")

    browser_req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token",
            "query_string": b"format=clash",
            "headers": [
                (b"host", b"deytt.space"),
                (b"accept", b"text/html"),
                (b"user-agent", b"Mozilla/5.0"),
            ],
            "scheme": "https",
            "server": ("deytt.space", 443),
            "app": app,
            "router": app.router,
        }
    )
    browser_resp = await ep("test-token", browser_req)
    assert browser_resp.status_code == 200
    assert b"proxies:" not in browser_resp.body
    assert b"happ." in browser_resp.body

    curl_req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token",
            "query_string": b"format=clash",
            "headers": [(b"user-agent", b"curl/8.5.0")],
        }
    )
    curl_resp = await ep("test-token", curl_req)
    assert curl_resp.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["", "format=hysteria"])
async def test_subscription_endpoint_keeps_happ_plain_text_unchanged(subscription_env, query):
    subscription_env()
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token",
            "query_string": query.encode(),
            "headers": [(b"user-agent", b"Happ/4.8.0")],
        }
    )

    response = await _endpoint(subscriptions, "/sub/token/{token}")("test-token", request)
    assert response.status_code == 200
    assert response.media_type.startswith("text/plain")
    assert "routing" in response.headers
    assert b"#profile-title:" in response.body
    assert b"hy2://" in response.body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "expected_name"),
    [
        ("expired", "❌ ключ истёк"),
        ("blocked_device", "устройство заблокировано"),
        ("device_limit", "⚠️ лимит устройств исчерпан"),
    ],
)
async def test_subscription_endpoint_returns_valid_empty_clash_yaml_on_denial(
    subscription_env, monkeypatch, scenario, expected_name
):
    if scenario == "expired":
        subscription_env(expired=True)
    elif scenario == "blocked_device":
        subscription_env()
        monkeypatch.setattr(subscriptions, "_happ_device_is_blocked", AsyncMock(return_value=True))
    else:
        subscription_env(device_limit=1)
        monkeypatch.setattr(subscriptions, "_happ_device_is_allowed", AsyncMock(return_value=False))

    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token",
            "query_string": b"",
            "headers": [(b"user-agent", b"FlClashX/0.2.0")],
        }
    )
    response = await _endpoint(subscriptions, "/sub/token/{token}")("test-token", request)
    assert response.status_code == 200
    assert response.media_type.startswith("text/yaml")
    parsed = yaml.safe_load(response.body.decode("utf-8"))
    assert parsed["proxies"] == [{"name": expected_name, "type": "socks5", "server": "127.0.0.1", "port": 1}]
    assert parsed["proxy-groups"][0]["proxies"] == [expected_name, "DIRECT"]
    assert parsed["rules"] == ["MATCH,DIRECT"]
    if scenario == "blocked_device":
        assert (
            base64.b64decode(response.headers["profile-title"].split("base64:", 1)[1]).decode("utf-8")
            == "deytt."
        )


def test_generate_clash_empty_subscription_without_reason_returns_empty_proxies():
    parsed = yaml.safe_load(protocols.generate_clash_empty_subscription())
    assert parsed["proxies"] == []
    assert parsed["proxy-groups"][0]["proxies"] == ["DIRECT"]
    assert parsed["rules"] == ["MATCH,DIRECT"]


@pytest.mark.asyncio
async def test_subscription_endpoint_admin_client_serves_clash_yaml(subscription_env):
    subscription_env(admin_client_token="admin-tok")
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/admin-tok",
            "query_string": b"",
            "headers": [(b"user-agent", b"FlClashX/0.2.0")],
        }
    )
    response = await _endpoint(subscriptions, "/sub/token/{token}")("admin-tok", request)
    assert response.status_code == 200
    assert response.media_type.startswith("text/yaml")
    parsed = yaml.safe_load(response.body.decode("utf-8"))
    assert len(parsed["proxies"]) == 5


@pytest.mark.asyncio
async def test_subscription_add_endpoint_serves_clash_yaml_for_flclash_and_html_for_browser(
    subscription_env,
):
    subscription_env()
    app = FastAPI()
    subscriptions.register(app)
    add_ep = next(route.endpoint for route in app.routes if route.path == "/sub/token/{token}/add")

    flclash_req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token/add",
            "query_string": b"",
            "headers": [(b"user-agent", b"FlClashX/v0.5.11 core/v1.19.34 Platform/linux")],
        }
    )
    flclash_resp = await add_ep("test-token", flclash_req)
    assert flclash_resp.status_code == 200
    assert flclash_resp.media_type.startswith("text/yaml")
    parsed = yaml.safe_load(flclash_resp.body.decode("utf-8"))
    assert len(parsed["proxies"]) == 5

    browser_req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/sub/token/test-token/add",
            "query_string": b"",
            "headers": [
                (b"host", b"deytt.space"),
                (b"accept", b"text/html"),
                (b"user-agent", b"Mozilla/5.0"),
            ],
            "scheme": "https",
            "server": ("deytt.space", 443),
            "app": app,
            "router": app.router,
        }
    )
    browser_resp = await add_ep("test-token", browser_req)
    assert browser_resp.status_code == 200
    assert browser_resp.media_type.startswith("text/html")
    assert b"happ://add/" in browser_resp.body
