"""Authenticated first-party device allowance, independent of Happ slots."""

from datetime import datetime, timezone, timedelta

from fastapi import Request
from fastapi.responses import JSONResponse

from app.telegram_webapp import APP_SESSION_TTL, SESSION_HEADER, hash_session_token
from .happ_metadata import _extract_happ_device_headers


def is_app_device_request(request: Request) -> bool:
    return request.headers.get("x-deytt-client", "") == "deytt-connect"


def app_device_class(device_os: str) -> str | None:
    platform = device_os.strip().casefold()
    if platform in {"windows", "linux", "macos", "mac os", "osx"}:
        return "desktop"
    if platform in {"android", "ios", "ipados"}:
        return "mobile"
    return None


def _error(status: int, code: str) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if code == "device_blocked":
        headers["X-Deytt-Device-Blocked"] = "1"
    return JSONResponse({"error": code}, status_code=status, headers=headers)


async def authorize_app_device(d, tg_id: int, request: Request, *, claim: bool = True):
    """Authorize an app install, optionally recording it after profile generation.

    Reuse the current connection because nested pool acquisition can deadlock imports.
    """
    token = request.headers.get(SESSION_HEADER, "")
    if not token or len(token) > 128:
        return _error(401, "session_expired")
    session = await d.conn.fetchrow(
        "SELECT tg_id, expires_at FROM tg_app_sessions WHERE token_hash=$1",
        hash_session_token(token),
    )
    if session is None:
        return _error(401, "session_expired")
    expiry = session["expires_at"]
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    now_utc = datetime.now(timezone.utc)
    if expiry <= now_utc:
        return _error(401, "session_expired")
    if int(session["tg_id"]) != tg_id:
        return _error(403, "session_owner_mismatch")
    if expiry - now_utc < timedelta(days=90):
        new_expiry = (now_utc + APP_SESSION_TTL).replace(tzinfo=None)
        await d.conn.execute(
            "UPDATE tg_app_sessions SET expires_at=$1 WHERE token_hash=$2",
            new_expiry, hash_session_token(token),
        )
    device = _extract_happ_device_headers(request)
    if device is None:
        return _error(400, "device_identity_required")
    device_class = app_device_class(device["device_os"])
    if device_class is None:
        return _error(400, "device_platform_required")

    async with d.transaction():
        await d.conn.fetchrow("SELECT tg_id FROM tg_users WHERE tg_id=$1 FOR UPDATE", tg_id)
        # Check if this specific HWID is blocked in happ_devices
        happ_row = await d.conn.fetchrow(
            "SELECT blocked_at FROM happ_devices WHERE tg_id=$1 AND hwid=$2",
            tg_id, device["hwid"],
        )
        if happ_row is not None and happ_row["blocked_at"] is not None:
            return _error(403, "device_blocked")

        current = await d.conn.fetchrow(
            "SELECT hwid, blocked_at FROM deytt_app_devices "
            "WHERE tg_id=$1 AND device_class=$2", tg_id, device_class,
        )
        if current is not None and current["hwid"] == device["hwid"] and current["blocked_at"] is not None:
            return _error(403, "device_blocked")

        # In deytt-connect there is no device limit restriction. Any new device is allowed
        # and occupies a slot in happ_devices so the user can see and clear it from the bot.
        if claim:
            await d.conn.execute(
                """INSERT INTO deytt_app_devices
                   (tg_id, hwid, device_os, os_version, device_model, user_agent, device_class, session_token_hash)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                   ON CONFLICT (tg_id, device_class) DO UPDATE SET
                       hwid=EXCLUDED.hwid,
                       blocked_at=CASE WHEN deytt_app_devices.hwid=EXCLUDED.hwid
                                       THEN deytt_app_devices.blocked_at ELSE NULL END,
                       device_os=EXCLUDED.device_os, os_version=EXCLUDED.os_version,
                       device_model=COALESCE(NULLIF(EXCLUDED.device_model, ''), deytt_app_devices.device_model),
                       user_agent=EXCLUDED.user_agent,
                       session_token_hash=EXCLUDED.session_token_hash""",
                tg_id, device["hwid"], device["device_os"], device["os_version"],
                device["device_model"], device["user_agent"], device_class, hash_session_token(token),
            )
            await d.conn.execute(
                """INSERT INTO happ_devices
                   (tg_id, hwid, device_os, os_version, device_model, user_agent, first_seen, last_seen)
                   VALUES ($1, $2, $3, $4, $5, $6, NOW(), NOW())
                   ON CONFLICT (tg_id, hwid) DO UPDATE SET
                       device_os=COALESCE(NULLIF(EXCLUDED.device_os, ''), happ_devices.device_os),
                       os_version=COALESCE(NULLIF(EXCLUDED.os_version, ''), happ_devices.os_version),
                       device_model=COALESCE(NULLIF(EXCLUDED.device_model, ''), happ_devices.device_model),
                       user_agent=COALESCE(NULLIF(EXCLUDED.user_agent, ''), happ_devices.user_agent),
                       last_seen=NOW()""",
                tg_id, device["hwid"], device["device_os"], device["os_version"],
                device["device_model"], device["user_agent"],
            )
    return None
