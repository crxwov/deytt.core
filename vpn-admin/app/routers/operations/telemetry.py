"""Owner views for collector-native traffic, app events and releases."""

from __future__ import annotations
from app.routers.shared import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Request,
    StarletteResponse,
    _admin_api_guard,
    db,
    logger,
    templates,
)

import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.routers._shared.admin import is_owner_role
from app.usage_tracker import SNAPSHOT_INTERVAL_SECONDS, usage_tracker

RELEASES_URL = "https://api.github.com/repos/crxwov/deytt.connect/releases?per_page=10"
RELEASE_CACHE_SECONDS = 300
_release_cache: dict = {"fetched_monotonic": 0.0, "checked_at": None, "releases": None}
_TRAFFIC_PERIODS = {
    "24h": ("minute", "1 day"),
    "7d": ("hour", "7 days"),
    "90d": ("hour", "90 days"),
    "24m": ("day", "24 months"),
}
_SHA256_DIGEST = re.compile(r"sha256:[0-9a-fA-F]{64}\Z")


def _github_url(value: object, path_prefix: str) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        return None
    if not parsed.path.startswith(path_prefix):
        return None
    return value


def _release_platform(name: str) -> str:
    name = name.lower()
    if name.endswith(".apk"):
        return "android"
    if name.endswith((".msi", ".exe")):
        return "windows"
    if name.endswith((".dmg", ".pkg")):
        return "macos"
    return "other"


def _normalize_releases(payload: object) -> list[dict]:
    if not isinstance(payload, list):
        raise ValueError("invalid_release_list")
    releases = []
    for item in payload[:10]:
        if not isinstance(item, dict) or not isinstance(item.get("tag_name"), str):
            continue
        release_url = _github_url(
            item.get("html_url"), "/crxwov/deytt.connect/releases/"
        )
        assets = []
        raw_assets = item.get("assets")
        if not isinstance(raw_assets, list):
            raw_assets = []
        for asset in raw_assets[:30]:
            if not isinstance(asset, dict) or not isinstance(asset.get("name"), str):
                continue
            download_count = asset.get("download_count")
            assets.append({
                "name": asset["name"][:160],
                "platform": _release_platform(asset["name"]),
                "download_count": (
                    download_count if type(download_count) is int and download_count >= 0
                    else None
                ),
                "size_bytes": (
                    asset["size"]
                    if type(asset.get("size")) is int and asset["size"] >= 0
                    else None
                ),
                "digest": (
                    asset["digest"].lower()
                    if isinstance(asset.get("digest"), str)
                    and _SHA256_DIGEST.fullmatch(asset["digest"])
                    else None
                ),
                "url": _github_url(
                    asset.get("browser_download_url"),
                    "/crxwov/deytt.connect/releases/download/",
                ),
            })
        releases.append({
            "tag": item["tag_name"][:80],
            "name": (
                item["name"][:160]
                if isinstance(item.get("name"), str) and item["name"]
                else item["tag_name"][:160]
            ),
            "published_at": item.get("published_at") if isinstance(item.get("published_at"), str) else None,
            "prerelease": item.get("prerelease") is True,
            "url": release_url,
            "assets": assets,
        })
    return releases


def _freshness() -> dict:
    sampled_at = usage_tracker.last_snapshot_at
    return {
        "collector_fresh": usage_tracker.has_fresh_snapshot(),
        "sampled_at": sampled_at.isoformat() if sampled_at else None,
        "expected_interval_seconds": SNAPSHOT_INTERVAL_SECONDS,
    }


async def _release_inventory() -> dict:
    cached = _release_cache["releases"]
    if cached is not None and time.monotonic() - _release_cache["fetched_monotonic"] < RELEASE_CACHE_SECONDS:
        return {
            "available": True, "stale": False,
            "checked_at": _release_cache["checked_at"], "releases": cached,
        }
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                RELEASES_URL,
                headers={
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
            response.raise_for_status()
            releases = _normalize_releases(response.json())
    except (httpx.HTTPError, ValueError):
        logger.warning("[TELEMETRY] GitHub release inventory unavailable")
        return {
            "available": cached is not None,
            "stale": cached is not None,
            "checked_at": _release_cache["checked_at"],
            "error": "upstream_unavailable",
            "releases": cached or [],
        }

    checked_at = datetime.now(timezone.utc).isoformat()
    _release_cache.update({
        "fetched_monotonic": time.monotonic(),
        "checked_at": checked_at,
        "releases": releases,
    })
    return {"available": True, "stale": False, "checked_at": checked_at, "releases": releases}


def register(app):
    @app.get("/telemetry", response_class=HTMLResponse)
    async def telemetry_page(r: Request):
        if not db.check_auth(r):
            return RedirectResponse(url="/", status_code=302)
        session = db.get_session(r)
        if not session or not is_owner_role(session.get("role", "")):
            return StarletteResponse("нужны права владельца", status_code=403)
        return templates.TemplateResponse(
            r,
            "telemetry.html",
            {"request": r, "csrf_token": session.get("csrf", "")},
        )

    @app.get("/api/telemetry/traffic")
    async def telemetry_traffic(r: Request, period: str = "7d", tg_id: int | None = None):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        if period not in _TRAFFIC_PERIODS or (tg_id is not None and tg_id <= 0):
            return JSONResponse({"error": "invalid_filter"}, status_code=422)
        granularity, interval = _TRAFFIC_PERIODS[period]
        try:
            async with db._pool.acquire() as conn:
                series = await conn.fetch("""
                    SELECT b.bucket_start, SUM(b.rx_bytes)::BIGINT AS rx_bytes,
                           SUM(b.tx_bytes)::BIGINT AS tx_bytes
                    FROM traffic_usage_buckets b
                    WHERE b.granularity = $1
                      AND b.bucket_start >= NOW() - $2::INTERVAL
                      AND ($3::BIGINT IS NULL OR b.tg_id = $3)
                    GROUP BY b.bucket_start ORDER BY b.bucket_start
                """, granularity, interval, tg_id)
                sources = await conn.fetch("""
                    SELECT b.source_id, SUM(b.rx_bytes)::BIGINT AS rx_bytes,
                           SUM(b.tx_bytes)::BIGINT AS tx_bytes
                    FROM traffic_usage_buckets b
                    WHERE b.granularity = $1
                      AND b.bucket_start >= NOW() - $2::INTERVAL
                      AND ($3::BIGINT IS NULL OR b.tg_id = $3)
                    GROUP BY b.source_id
                    ORDER BY SUM(b.rx_bytes + b.tx_bytes) DESC
                    LIMIT 12
                """, granularity, interval, tg_id)
                earliest = await conn.fetchval("""
                    SELECT MIN(b.bucket_start)
                    FROM traffic_usage_buckets b
                    WHERE b.granularity = $1 AND ($2::BIGINT IS NULL OR b.tg_id = $2)
                """, granularity, tg_id)
        except Exception as exc:
            logger.warning("[TELEMETRY] traffic query failed: %s", type(exc).__name__)
            return JSONResponse({"error": "traffic_unavailable"}, status_code=503)
        return JSONResponse({
            "period": period,
            "granularity": granularity,
            "history_available": bool(series),
            "history_from": earliest.isoformat() if earliest else None,
            "freshness": _freshness(),
            "direction": "collector_rx_tx",
            "attribution": "collector_source_only",
            "aggregation": "sum_of_collector_sources",
            "cross_source_overlap_possible": True,
            "series": [
                {
                    "bucket_start": row["bucket_start"].isoformat(),
                    "rx_bytes": int(row["rx_bytes"] or 0),
                    "tx_bytes": int(row["tx_bytes"] or 0),
                }
                for row in series
            ],
            "sources": [
                {
                    "source_id": row["source_id"],
                    "rx_bytes": int(row["rx_bytes"] or 0),
                    "tx_bytes": int(row["tx_bytes"] or 0),
                }
                for row in sources
            ],
        })

    @app.get("/api/telemetry/apps")
    async def telemetry_apps(r: Request, tg_id: int | None = None):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        if tg_id is not None and tg_id <= 0:
            return JSONResponse({"error": "invalid_filter"}, status_code=422)
        try:
            async with db._pool.acquire() as conn:
                devices = await conn.fetch("""
                    SELECT device_class, COUNT(*) AS known_devices,
                           COUNT(*) FILTER (
                               WHERE last_seen >= NOW() - INTERVAL '30 days'
                           ) AS seen_30d
                    FROM deytt_app_known_devices
                    WHERE ($1::BIGINT IS NULL OR tg_id = $1)
                    GROUP BY device_class
                    ORDER BY device_class
                """, tg_id)
                summary = await conn.fetchrow("""
                    SELECT COUNT(*) AS event_count, MIN(created_at) AS first_event_at
                    FROM app_client_events
                    WHERE created_at >= NOW() - INTERVAL '30 days'
                      AND ($1::BIGINT IS NULL OR tg_id = $1)
                """, tg_id)
                groups = await conn.fetch("""
                    SELECT platform, app_version, error_code,
                           COUNT(*) AS event_count, MAX(created_at) AS last_seen_at
                    FROM app_client_events
                    WHERE created_at >= NOW() - INTERVAL '30 days'
                      AND ($1::BIGINT IS NULL OR tg_id = $1)
                    GROUP BY platform, app_version, error_code
                    ORDER BY COUNT(*) DESC, MAX(created_at) DESC
                    LIMIT 50
                """, tg_id)
                recent = await conn.fetch("""
                    SELECT tg_id, platform, app_version, error_code, created_at
                    FROM app_client_events
                    WHERE created_at >= NOW() - INTERVAL '30 days'
                      AND ($1::BIGINT IS NULL OR tg_id = $1)
                    ORDER BY created_at DESC LIMIT 50
                """, tg_id)
        except Exception as exc:
            logger.warning("[TELEMETRY] app query failed: %s", type(exc).__name__)
            return JSONResponse({"error": "app_telemetry_unavailable"}, status_code=503)
        return JSONResponse({
            "tg_id": tg_id,
            "device_retention_days": 30,
            "devices": [
                {
                    "platform": row["device_class"],
                    "known_devices": int(row["known_devices"] or 0),
                    "seen_30d": int(row["seen_30d"] or 0),
                }
                for row in devices
            ],
            "event_retention_days": 30,
            "event_count_30d": int(summary["event_count"] or 0) if summary else 0,
            "first_event_at": (
                summary["first_event_at"].isoformat()
                if summary and summary["first_event_at"] else None
            ),
            "groups": [
                {
                    "platform": row["platform"],
                    "version": row["app_version"],
                    "code": row["error_code"],
                    "count": int(row["event_count"] or 0),
                    "last_seen_at": row["last_seen_at"].isoformat(),
                }
                for row in groups
            ],
            "recent": [
                {
                    "tg_id": int(row["tg_id"]),
                    "platform": row["platform"],
                    "version": row["app_version"],
                    "code": row["error_code"],
                    "created_at": row["created_at"].isoformat(),
                }
                for row in recent
            ],
        })

    @app.get("/api/telemetry/releases")
    async def telemetry_releases(r: Request):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        return JSONResponse(await _release_inventory())
