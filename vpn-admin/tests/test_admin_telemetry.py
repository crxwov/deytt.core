from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app._database.migrations import telemetry as telemetry_migration
from app.database import db
from app.routers._shared.admin import role_allows_path
from app.routers.operations import register as register_operations
from app.routers.operations import telemetry as telemetry_routes
from app.routers.tg.mobile_diagnostics import register as register_mobile_diagnostics
from app.security import is_sensitive_admin_read


def test_telemetry_pages_and_api_routes_are_registered():
    admin = APIRouter(prefix="/admin")
    register_operations(admin)
    miniapp = APIRouter()
    register_mobile_diagnostics(miniapp)
    paths = {
        (route.path, method)
        for route in [*admin.routes, *miniapp.routes]
        for method in getattr(route, "methods", set())
    }

    assert ("/admin/telemetry", "GET") in paths
    assert ("/admin/api/telemetry/traffic", "GET") in paths
    assert ("/admin/api/telemetry/apps", "GET") in paths
    assert ("/admin/api/telemetry/releases", "GET") in paths
    assert ("/api/tg/app-events", "POST") in paths
    assert is_sensitive_admin_read("/admin/telemetry")
    assert is_sensitive_admin_read("/admin/api/telemetry/apps")
    assert role_allows_path("owner", "GET", "/admin/api/telemetry/apps")
    assert not role_allows_path("observer", "GET", "/admin/api/telemetry/apps")


def test_telemetry_page_renders_for_owner_only(monkeypatch):
    app = FastAPI()
    admin = APIRouter(prefix="/admin")
    register_operations(admin)
    app.include_router(admin)
    monkeypatch.setattr(db, "check_auth", lambda _request: True)
    monkeypatch.setattr(db, "get_session", lambda _request: {"role": "owner", "csrf": "csrf"})

    response = TestClient(app).get("/admin/telemetry")

    assert response.status_code == 200
    assert 'aria-labelledby="trafficTitle"' in response.text
    assert "/admin/static/js/telemetry.js" in response.text
    assert response.text.count(
        'class="table-container telemetry-table-wrap" tabindex="0" role="region" aria-label='
    ) == 5
    telemetry_css = Path(__file__).resolve().parents[1] / "static" / "css" / "telemetry.css"
    assert ".telemetry-table-wrap:focus-visible" in telemetry_css.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_telemetry_migration_creates_bounded_storage():
    class Connection:
        def __init__(self):
            self.queries = []

        async def execute(self, query):
            self.queries.append(query)

    connection = Connection()
    await telemetry_migration.apply(connection)
    sql = "\n".join(connection.queries)

    assert "traffic_usage_buckets" in sql
    assert "CHECK (granularity IN ('minute', 'hour', 'day'))" in sql
    assert "tg_id BIGINT REFERENCES tg_users(tg_id) ON DELETE CASCADE" in sql
    assert "app_client_events" in sql
    assert "PRIMARY KEY (tg_id, event_id)" in sql
    assert "schema_version = 1" in sql


def test_release_inventory_normalizes_download_counts_and_rejects_untrusted_urls():
    releases = telemetry_routes._normalize_releases([{
        "tag_name": "v0.11.83",
        "name": "Connect",
        "published_at": "2026-11-02T00:00:00Z",
        "prerelease": False,
        "html_url": "https://github.com/crxwov/deytt.connect/releases/tag/v0.11.83",
        "assets": [
            {
                "name": "deytt-connect.apk",
                "download_count": 12,
                "size": 100,
                "digest": "sha256:" + "a" * 64,
                "browser_download_url": "https://github.com/crxwov/deytt.connect/releases/download/v0.11.83/app.apk",
            },
            {
                "name": "malicious.exe",
                "download_count": None,
                "size": 5,
                "digest": None,
                "browser_download_url": "https://example.test/file.exe",
            },
        ],
    }])

    assert releases[0]["assets"][0]["platform"] == "android"
    assert releases[0]["assets"][0]["download_count"] == 12
    assert releases[0]["assets"][0]["digest"] == "sha256:" + "a" * 64
    assert releases[0]["assets"][1]["download_count"] is None
    assert releases[0]["assets"][1]["url"] is None


@pytest.mark.parametrize("collector_fresh", [True, False])
def test_traffic_api_keeps_stale_history_and_labels_collector_freshness(monkeypatch, collector_fresh):
    sampled_at = datetime(2026, 11, 2, 10, tzinfo=timezone.utc)

    class Pool:
        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def fetch(self, query, *args):
            assert args == ("hour", "7 days", 42001)
            if "GROUP BY b.bucket_start" in query:
                return [{"bucket_start": sampled_at, "rx_bytes": 1024, "tx_bytes": 2048}]
            return [{"source_id": "hysteria:9999:node", "rx_bytes": 1024, "tx_bytes": 2048}]

        async def fetchval(self, query, *args):
            assert args == ("hour", 42001)
            return sampled_at

    app = FastAPI()
    admin = APIRouter(prefix="/admin")
    register_operations(admin)
    app.include_router(admin)
    monkeypatch.setattr(telemetry_routes, "_admin_api_guard", lambda *_args, **_kwargs: ({"role": "owner"}, None))
    monkeypatch.setattr(telemetry_routes.db, "_pool", Pool())
    monkeypatch.setattr(
        telemetry_routes.usage_tracker,
        "has_fresh_snapshot",
        lambda: collector_fresh,
    )
    monkeypatch.setattr(telemetry_routes.usage_tracker, "last_snapshot_at", sampled_at)

    response = TestClient(app).get("/admin/api/telemetry/traffic?period=7d&tg_id=42001")

    assert response.status_code == 200
    data = response.json()
    assert data["granularity"] == "hour"
    assert data["direction"] == "collector_rx_tx"
    assert data["attribution"] == "collector_source_only"
    assert data["aggregation"] == "sum_of_collector_sources"
    assert data["cross_source_overlap_possible"] is True
    assert data["freshness"]["collector_fresh"] is collector_fresh
    assert data["series"][0]["rx_bytes"] == 1024


def test_apps_api_filters_personal_events_and_known_devices(monkeypatch):
    event_at = datetime(2026, 11, 2, 10, tzinfo=timezone.utc)

    class Pool:
        def __init__(self):
            self.filters = []

        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def fetch(self, query, *args):
            self.filters.append(args)
            if "deytt_app_known_devices" in query:
                return [{"device_class": "mobile", "known_devices": 2, "seen_30d": 1}]
            if "GROUP BY platform" in query:
                return [{
                    "platform": "android", "app_version": "0.11.83",
                    "error_code": "download/dns", "event_count": 3,
                    "last_seen_at": event_at,
                }]
            return [{
                "tg_id": 42001, "platform": "android", "app_version": "0.11.83",
                "error_code": "download/dns", "created_at": event_at,
            }]

        async def fetchrow(self, query, *args):
            self.filters.append(args)
            return {"event_count": 3, "first_event_at": event_at}

    pool = Pool()
    app = FastAPI()
    admin = APIRouter(prefix="/admin")
    register_operations(admin)
    app.include_router(admin)
    monkeypatch.setattr(
        telemetry_routes, "_admin_api_guard", lambda *_args, **_kwargs: ({"role": "owner"}, None)
    )
    monkeypatch.setattr(telemetry_routes.db, "_pool", pool)

    response = TestClient(app).get("/admin/api/telemetry/apps?tg_id=42001")

    assert response.status_code == 200
    assert pool.filters == [(42001,), (42001,), (42001,), (42001,)]
    data = response.json()
    assert data["devices"][0]["known_devices"] == 2
    assert data["groups"][0]["count"] == 3
    assert data["recent"][0]["tg_id"] == 42001


@pytest.mark.asyncio
async def test_release_inventory_falls_back_to_stale_cache(monkeypatch):
    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, *_args, **_kwargs):
            raise telemetry_routes.httpx.ConnectError("offline")

    cached = [{"tag": "v0.11.83", "assets": []}]
    monkeypatch.setattr(
        telemetry_routes,
        "_release_cache",
        {"fetched_monotonic": 0.0, "checked_at": "2026-11-01T00:00:00+00:00", "releases": cached},
    )
    monkeypatch.setattr(telemetry_routes.time, "monotonic", lambda: 500.0)
    monkeypatch.setattr(telemetry_routes.httpx, "AsyncClient", lambda **_kwargs: Client())

    result = await telemetry_routes._release_inventory()

    assert result["available"] is True
    assert result["stale"] is True
    assert result["error"] == "upstream_unavailable"
    assert result["releases"] == cached
