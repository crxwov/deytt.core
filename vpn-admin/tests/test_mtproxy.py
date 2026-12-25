"""Регрессии генерации Telegram-прокси: ссылки, конфиг узла, метрики, маршруты."""

import re
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app import mtproxy
from app.config import (
    MTPROXY_PINNED_SOURCE_SHA256,
    MTPROXY_PINNED_SOURCE_URL,
    Settings,
    settings,
)
from app.mtproxy import deploy
from app.routers import register_routes


def iter_registered_routes(app):
    for route in app.routes:
        effective_routes = getattr(route, "effective_route_contexts", None)
        if effective_routes:
            yield from effective_routes()
        else:
            yield route


def test_mtproxy_bootstrap_defaults_to_pinned_upstream_release(monkeypatch):
    isolated = Settings(_env_file=None)
    assert isolated.mtproxy_source_url == MTPROXY_PINNED_SOURCE_URL
    assert isolated.mtproxy_source_sha256 == MTPROXY_PINNED_SOURCE_SHA256

    monkeypatch.setattr(
        settings,
        "mtproxy_source_url",
        "https://github.com/alexbers/mtprotoproxy/archive/refs/heads/stable.tar.gz",
    )
    monkeypatch.setattr(settings, "mtproxy_source_sha256", "")
    assert deploy._bootstrap_source() == (
        MTPROXY_PINNED_SOURCE_URL,
        MTPROXY_PINNED_SOURCE_SHA256,
    )


def test_mtproxy_bootstrap_still_rejects_unpinned_custom_source(monkeypatch):
    monkeypatch.setattr(settings, "mtproxy_source_url", "https://example.invalid/engine.tgz")
    monkeypatch.setattr(settings, "mtproxy_source_sha256", "")
    with pytest.raises(RuntimeError, match="MTPROXY_SOURCE_SHA256"):
        deploy._bootstrap_source()


# ── секреты и ссылки ────────────────────────────────────────────────────────

def test_generate_secret_is_unique_hex32():
    secrets = {mtproxy.generate_secret() for _ in range(200)}
    assert len(secrets) == 200
    for secret in secrets:
        assert re.fullmatch(r"[0-9a-f]{32}", secret)


def test_proxy_names_match_engine_allowed_charset():
    name = mtproxy.generate_proxy_name(123456789)
    assert mtproxy.NAME_RE.fullmatch(name)
    assert name.startswith("tg123456789_")


@pytest.mark.parametrize("tg_id", [0, -5, "x", None, 2 ** 63])
def test_proxy_name_rejects_bad_tg_id(tg_id):
    with pytest.raises((ValueError, TypeError)):
        mtproxy.generate_proxy_name(tg_id)


def test_tls_link_embeds_domain_hex_and_roundtrips():
    secret = "ab" * 16
    link = mtproxy.build_proxy_link("nl.example.com", 2083, "tls", secret, "www.cloudflare.com")
    query = parse_qs(urlparse(link).query)
    assert urlparse(link).scheme == "tg"
    assert query["server"] == ["nl.example.com"]
    assert query["port"] == ["2083"]
    payload = query["secret"][0]
    assert payload.startswith("ee")
    assert payload[2:34] == secret
    assert bytes.fromhex(payload[34:]).decode() == "www.cloudflare.com"


def test_secure_and_classic_link_formats():
    secret = "01" * 16
    assert mtproxy.build_proxy_link("h", 443, "secure", secret, "") == (
        "tg://proxy?server=h&port=443&secret=dd" + secret
    )
    assert mtproxy.build_proxy_link("h", 443, "classic", secret, "", tme=True).startswith(
        "https://t.me/proxy?server=h&port=443&secret=" + secret
    )


def test_tls_link_requires_domain():
    with pytest.raises(ValueError):
        mtproxy.secret_for_link("tls", "ab" * 16, "")


# ── конфигурация узла ────────────────────────────────────────────────────────

def _proxies():
    return [
        {
            "name": "tg10_abc123", "secret_hex": "a1" * 16, "max_conns": 8,
            "quota_bytes": 5 * 2 ** 30, "expires_at": datetime(2027, 1, 31),
        },
        {
            "name": "tg11_def456", "secret_hex": "b2" * 16, "max_conns": 10,
            "quota_bytes": 0, "expires_at": None,
        },
    ]


def test_node_config_executes_with_stdlib_runpy(tmp_path):
    import runpy

    content = mtproxy.render_node_config(
        _proxies(), port=2083, tls_domain="www.cloudflare.com", metrics_port=8383,
    )
    path = tmp_path / "config.py"
    path.write_text(content, encoding="utf-8")
    config = runpy.run_path(str(path))

    assert config["PORT"] == 2083
    assert config["USERS"] == {"tg10_abc123": "a1" * 16, "tg11_def456": "b2" * 16}
    assert config["USER_MAX_TCP_CONNS"] == {"tg10_abc123": 8, "tg11_def456": 10}
    assert config["USER_DATA_QUOTA"] == {"tg10_abc123": 5 * 2 ** 30}
    # стабильная ветка mtprotoproxy парсит срок как строку DD/MM/YYYY
    assert config["USER_EXPIRATIONS"] == {"tg10_abc123": "31/01/2027"}
    assert config["MODES"] == {"classic": False, "secure": True, "tls": True}
    assert config["TLS_DOMAIN"] == "www.cloudflare.com"
    assert config["METRICS_LISTEN_ADDR_IPV4"] == "127.0.0.1"


def test_node_config_without_tls_domain_falls_back_to_classic_modes(tmp_path):
    import runpy

    content = mtproxy.render_node_config([], port=443, tls_domain="", metrics_port=8383)
    path = tmp_path / "config.py"
    path.write_text(content, encoding="utf-8")
    config = runpy.run_path(str(path))
    assert config["USERS"] == {}
    assert config["MODES"] == {"classic": True, "secure": True, "tls": False}
    assert "TLS_DOMAIN" not in config


@pytest.mark.parametrize(
    "proxy",
    [
        {"name": "evil'; import os; #", "secret_hex": "a1" * 16, "max_conns": 4,
         "quota_bytes": 0, "expires_at": None},
        {"name": "tg1_ok", "secret_hex": "not-hex", "max_conns": 4,
         "quota_bytes": 0, "expires_at": None},
        {"name": "tg1_ok", "secret_hex": "a1" * 16, "max_conns": 0,
         "quota_bytes": 0, "expires_at": None},
        {"name": "tg1_ok", "secret_hex": "a1" * 16, "max_conns": 4,
         "quota_bytes": -1, "expires_at": None},
    ],
)
def test_node_config_rejects_untrusted_values(proxy):
    with pytest.raises(ValueError):
        mtproxy.render_node_config([proxy], port=443, tls_domain="a.example")


def test_node_config_rejects_duplicate_names():
    rows = _proxies()
    rows[1]["name"] = rows[0]["name"]
    with pytest.raises(ValueError):
        mtproxy.render_node_config(rows, port=443, tls_domain="a.example")


def test_config_hash_is_stable_and_sensitive():
    base = mtproxy.render_node_config(_proxies(), port=443, tls_domain="a.example")
    again = mtproxy.render_node_config(
        sorted(_proxies(), key=lambda item: item["name"]), port=443, tls_domain="a.example",
    )
    assert mtproxy.config_hash(base) == mtproxy.config_hash(again)
    other = mtproxy.render_node_config(_proxies(), port=444, tls_domain="a.example")
    assert mtproxy.config_hash(base) != mtproxy.config_hash(other)


# ── метрики ──────────────────────────────────────────────────────────────────

METRICS_SAMPLE = """# HELP mtprotoproxy_uptime proxy uptime
# TYPE mtprotoproxy_uptime counter
mtprotoproxy_uptime 3600.42
mtprotoproxy_user_connects{user="tg10_abc123"} 42
mtprotoproxy_user_connects_curr{user="tg10_abc123"} 3
mtprotoproxy_user_octets{user="tg10_abc123"} 123456789
mtprotoproxy_user_octets_from{user="tg10_abc123"} 1000
mtprotoproxy_user_octets_to{user="tg10_abc123"} 122456789
mtprotoproxy_user_connects_curr{user="tg11_def456"} 0
"""


def test_parse_metrics_extracts_live_user_stats():
    result = mtproxy.parse_metrics(METRICS_SAMPLE)
    assert result["users"]["tg10_abc123"] == {
        "connects": 42, "curr_connects": 3, "octets": 123456789,
        "octets_from": 1000, "octets_to": 122456789,
    }
    assert result["users"]["tg11_def456"] == {"curr_connects": 0}
    assert re.fullmatch(r"\d{14}", result["epoch"])


def test_parse_metrics_epoch_stable_until_restart():
    first = mtproxy.parse_metrics(METRICS_SAMPLE)
    second = mtproxy.parse_metrics(METRICS_SAMPLE)
    assert first["epoch"] == second["epoch"]
    restarted = mtproxy.parse_metrics(METRICS_SAMPLE.replace("3600.42", "5.0"))
    assert restarted["epoch"] != first["epoch"]


def test_parse_metrics_ignores_garbage():
    result = mtproxy.parse_metrics("total garbage\nmtprotoproxy_uptime\n")
    assert result["users"] == {}
    assert result["epoch"] == ""


# ── маршруты и гарды ─────────────────────────────────────────────────────────

def build_app():
    app = FastAPI()
    register_routes(app)
    return app


def test_tg_proxy_routes_registered_once():
    signatures = [
        (route.path, method)
        for route in iter_registered_routes(build_app())
        for method in getattr(route, "methods", set())
        if "tg-proxies" in getattr(route, "path", "")
    ]
    for signature in (
        ("/admin/tg-proxies", "GET"),
        ("/admin/api/tg-proxies", "POST"),
        ("/admin/api/tg-proxies/{proxy_id}/revoke", "POST"),
        ("/admin/api/tg-proxies/{proxy_id}", "DELETE"),
        ("/admin/api/tg-proxies/sync", "POST"),
        ("/admin/api/tg-proxies/nodes", "POST"),
        ("/admin/api/tg-proxies/nodes/{server_id}/bootstrap", "POST"),
    ):
        assert signatures.count(signature) == 1, signature


def test_proxy_page_requires_auth():
    client = TestClient(build_app())
    response = client.get("/admin/tg-proxies", follow_redirects=False)
    assert response.status_code in (302, 307)

    api = client.post(
        "/admin/api/tg-proxies", json={"tg_id": 1, "server_id": 1},
    )
    assert api.status_code == 401


def test_proxy_api_requires_csrf_even_with_session():
    from app.database import db
    from app._database.repositories import _hash_session_token

    token = "tg-proxy-csrf-test"
    token_hash = _hash_session_token(token)
    db._sessions[token_hash] = {
        "user_id": 1, "role": "admin", "csrf": "expected-token",
    }
    client = TestClient(build_app())
    client.cookies.set("session_token", token, path="/admin")
    response = client.post("/admin/api/tg-proxies", json={"tg_id": 1, "server_id": 1})
    assert response.status_code == 403
    db._sessions.pop(token_hash, None)


@pytest.mark.asyncio
async def test_record_node_stats_tolerates_small_epoch_jitter_and_tracks_restart():
    from app.mtproxy import metrics as mt_metrics

    class Cursor:
        def __init__(self, rows=None, row=None):
            self._rows = rows or []
            self._row = row

        async def fetchall(self):
            return self._rows

        async def fetchone(self):
            return self._row

    class FakeDb:
        def __init__(self, counter_row):
            self.counter_row = counter_row
            self.updates = []

        async def execute(self, query, args=()):
            if "FROM tg_proxies WHERE server_id=?" in query:
                return Cursor(rows=[(7, "tg10_abc123")])
            if "FROM tg_proxy_counters WHERE proxy_id=?" in query:
                return Cursor(row=self.counter_row)
            if "UPDATE tg_proxy_counters" in query:
                self.updates.append((query, args))
            return Cursor()

    # 1-second epoch jitter with monotonic octets should preserve delta (1500 - 1000 = 500)
    db_jitter = FakeDb(("20261012120000", 1000, 5000, 10, 50))
    await mt_metrics.record_node_stats(
        db_jitter,
        1,
        {
            "epoch": "20261012120001",
            "users": {"tg10_abc123": {"curr_connects": 1, "octets": 1500, "connects": 12}},
        },
    )
    assert len(db_jitter.updates) == 1
    assert db_jitter.updates[0][1][:4] == (1500, 5500, 12, 52)

    # Genuine restart (counter reset + new epoch) adds post-restart octets to base total
    db_restart = FakeDb(("20261012120000", 1000, 5000, 10, 50))
    await mt_metrics.record_node_stats(
        db_restart,
        1,
        {
            "epoch": "20261012130000",
            "users": {"tg10_abc123": {"curr_connects": 1, "octets": 300, "connects": 2}},
        },
    )
    assert len(db_restart.updates) == 1
    assert db_restart.updates[0][1][:5] == ("20261012130000", 300, 5300, 2, 52)


@pytest.mark.asyncio
async def test_issue_plan_survives_partial_node_sync_failure(monkeypatch):
    from app.mtproxy import plans

    class Cursor:
        def __init__(self, rows=None, row=None):
            self._rows = rows or []
            self._row = row

        async def fetchall(self):
            return self._rows

        async def fetchone(self):
            return self._row

    class FakeDb:
        def __init__(self):
            self.executed = []

        def connect(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def transaction(self):
            return self

        async def execute(self, query, args=()):
            self.executed.append((query, args))
            if "FROM tg_users" in query:
                return Cursor(row=("premium", None, None))
            if "FROM proxy_plans" in query and "status='active'" in query:
                return Cursor(row=None)
            if "self_grant_claimed_at IS NOT NULL" in query:
                return Cursor(row=None)
            if "INSERT INTO proxy_plans" in query:
                return Cursor(row=(42,))
            if "COUNT(*) FROM tg_proxies" in query:
                return Cursor(row=(2,))
            if "DISTINCT server_id" in query:
                return Cursor(rows=[(1,), (2,)])
            return Cursor()

    # Two ready servers: server 1 and server 2
    async def fake_servers(d):
        return [
            {"id": 1, "mtproxy_installed_at": "2026-10-17", "mtproxy_endpoint": "nl.example.com", "mtproxy_port": 443},
            {"id": 2, "mtproxy_installed_at": "2026-10-17", "mtproxy_endpoint": "de.example.com", "mtproxy_port": 443},
        ]

    # Server 1 succeeds, Server 2 fails
    async def fake_sync(d, server_id):
        if server_id == 2:
            raise RuntimeError("node 2 ssh connection timed out")
        return {"changed": True, "hash": "abc"}

    monkeypatch.setattr(plans, "_list_enabled_servers", fake_servers)
    monkeypatch.setattr(plans, "sync_server_in_transaction", fake_sync)

    db = FakeDb()
    result = await plans.issue_plan(db, tg_id=123, quota_bytes=100 * 1024**3, months=1, note="bot")
    assert result["plan_id"] == 42
    # Only server 1's key survived
    assert len(result["keys"]) == 1
    assert result["keys"][0]["server_id"] == 1
    assert any("узел 2" in w for w in result["warnings"])
    # Verified that DELETE was issued for failed server 2
    deletes = [args for q, args in db.executed if "DELETE FROM tg_proxies" in q]
    assert deletes == [(42, 2)]


@pytest.mark.asyncio
async def test_revoke_plan_survives_partial_node_sync_failure(monkeypatch):
    from app.mtproxy import plans

    class Cursor:
        def __init__(self, rows=None, row=None):
            self._rows = rows or []
            self._row = row

        async def fetchall(self):
            return self._rows

        async def fetchone(self):
            return self._row

    class FakeDb:
        def __init__(self):
            self.executed = []

        def connect(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def transaction(self):
            return self

        async def execute(self, query, args=()):
            self.executed.append((query, args))
            if "FROM tg_proxies WHERE plan_id=?" in query:
                return Cursor(rows=[(1,), (2,)])
            if "SELECT COALESCE(SUM(c.total_octets), 0)" in query:
                return Cursor(row=(1000,))
            if "SELECT quota_exempt_bytes" in query:
                return Cursor(row=(0,))
            return Cursor()

    async def fake_sync(d, server_id):
        if server_id == 2:
            raise RuntimeError("node 2 ssh connection timed out")
        return {"changed": True, "hash": "abc"}

    monkeypatch.setattr(plans, "sync_server_in_transaction", fake_sync)

    db = FakeDb()
    result = await plans.revoke_plan(db, plan_id=42, reason="expired")
    assert result["plan_id"] == 42
    assert result["revoked_servers"] == [1]
    # Check that update queries were executed
    assert any("UPDATE tg_proxies SET status='revoked'" in q for q, _ in db.executed)
    assert any("UPDATE proxy_plans SET status='revoked'" in q for q, _ in db.executed)


