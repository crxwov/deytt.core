"""Authenticated, bounded payloads used by the native route quality probe."""

from __future__ import annotations

import json
import re
from uuid import UUID
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.database import db
from app.routers._shared.operations import check_rate_limit

from .common import _err
from .session import _fetch_user, _require_tg_id

SAMPLE_BYTES = 32 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
SAMPLES_PER_ACCOUNT = 64
SAMPLE_WINDOW_SECONDS = 600
MAX_CONCURRENT_SAMPLES = 16
MAX_CONCURRENT_SAMPLES_PER_USER = 2
_active_samples = 0
_active_samples_by_user: dict[int, int] = {}
APP_EVENT_MAX_BYTES = 2048
APP_EVENT_RATE_LIMIT = 100
APP_EVENT_RATE_WINDOW_SECONDS = 24 * 60 * 60
_APP_EVENT_STAGES = {"account", "download", "validate", "awg", "save", "pair"}
_APP_EVENT_CODES = {
    "invalid_response", "cancelled", "deadline", "tls_trust", "tls", "dns",
    "timeout", "connect", "connection_interrupted", "storage", "unknown",
}
_APP_VERSION = re.compile(r"\d+(?:\.\d+){1,3}(?:[-+][A-Za-z0-9.-]{1,16})?\Z")
_HTTP_ERROR = re.compile(r"http_[1-5]\d{2}\Z")


async def _sample_payload(tg_id: int | None = None) -> AsyncIterator[bytes]:
    global _active_samples
    try:
        chunk = b"d" * CHUNK_BYTES
        remaining = SAMPLE_BYTES
        while remaining:
            part = min(remaining, CHUNK_BYTES)
            yield chunk[:part]
            remaining -= part
    finally:
        _active_samples = max(0, _active_samples - 1)
        if tg_id is not None:
            current = _active_samples_by_user.get(tg_id, 0)
            if current <= 1:
                _active_samples_by_user.pop(tg_id, None)
            else:
                _active_samples_by_user[tg_id] = current - 1


def register(router: APIRouter) -> None:
    @router.post("/api/tg/app-events", include_in_schema=False)
    async def app_failure_event(request: Request):
        tg_id, error = await _require_tg_id(request)
        if error:
            return error
        # shortcut: rate limiting is process-local; share storage if this endpoint scales across workers.
        if not check_rate_limit(
            f"tg:{tg_id}", "app_failure_event",
            limit=APP_EVENT_RATE_LIMIT, period=APP_EVENT_RATE_WINDOW_SECONDS,
        ):
            return _err(429, "event_rate_limited")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return _err(415, "json_required")
        content_length = request.headers.get("content-length")
        if content_length is not None:
            if not content_length.isdigit():
                return _err(400, "invalid_event")
            if int(content_length) > APP_EVENT_MAX_BYTES:
                return _err(413, "event_too_large")

        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > APP_EVENT_MAX_BYTES:
                return _err(413, "event_too_large")
            body.extend(chunk)
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _err(400, "invalid_event")

        required_fields = {"event_id", "schema_version", "platform", "version", "code"}
        if not isinstance(payload, dict) or set(payload) != required_fields:
            return _err(422, "invalid_event")
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            return _err(422, "invalid_event")
        platform = payload["platform"]
        if not isinstance(platform, str) or platform not in {"android", "windows"}:
            return _err(422, "invalid_event")
        version = payload["version"]
        if not isinstance(version, str) or len(version) > 32 or not _APP_VERSION.fullmatch(version):
            return _err(422, "invalid_event")
        code = payload["code"]
        if not isinstance(code, str) or len(code) > 48 or code.count("/") != 1:
            return _err(422, "invalid_event")
        stage, cause = code.split("/", 1)
        if stage not in _APP_EVENT_STAGES or not (
            cause in _APP_EVENT_CODES or _HTTP_ERROR.fullmatch(cause)
        ):
            return _err(422, "invalid_event")
        try:
            event_id = UUID(payload["event_id"])
        except (AttributeError, TypeError, ValueError):
            return _err(422, "invalid_event")

        async with db._pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO app_client_events
                    (tg_id, event_id, schema_version, platform, app_version, error_code)
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (tg_id, event_id) DO NOTHING
            """, tg_id, event_id, 1, platform, version, code)
        return JSONResponse(
            {"accepted": True}, status_code=202,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/tg/mobile/probe/download", include_in_schema=False)
    async def mobile_probe_download(request: Request):
        tg_id, error = await _require_tg_id(request)
        if error:
            return error
        if not check_rate_limit(
            f"tg:{tg_id}",
            "mobile_route_sample",
            limit=SAMPLES_PER_ACCOUNT,
            period=SAMPLE_WINDOW_SECONDS,
        ):
            return _err(429, "sample_rate_limited")
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")
        global _active_samples
        if _active_samples_by_user.get(tg_id, 0) >= MAX_CONCURRENT_SAMPLES_PER_USER:
            return _err(429, "sample_busy")
        if _active_samples >= MAX_CONCURRENT_SAMPLES:
            return _err(429, "sample_busy")
        _active_samples += 1
        _active_samples_by_user[tg_id] = _active_samples_by_user.get(tg_id, 0) + 1

        return StreamingResponse(
            _sample_payload(tg_id),
            media_type="application/octet-stream",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Content-Length": str(SAMPLE_BYTES),
                "X-Content-Type-Options": "nosniff",
            },
        )
