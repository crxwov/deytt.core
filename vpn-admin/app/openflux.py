"""Optional per-device OpenFlux issuance. No subscription token alone is sufficient."""
from __future__ import annotations

import asyncio
import base64
import contextlib
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import re
import time
from urllib.parse import urlsplit

import aiohttp
from fastapi.responses import JSONResponse

from app.database import db
from app.logging_config import get_logger
from app.telegram_webapp import SESSION_HEADER, hash_session_token
from app.routers._shared.app_devices import authorize_app_device, is_app_device_request
from app.routers._shared.happ_metadata import _extract_happ_device_headers, _happ_device_is_blocked
from app.routers._shared.subscriptions import _subscription_is_active

logger = get_logger("openflux")
LEASE_SECONDS = 1800
RECONCILE_SECONDS = 15
MAX_RESPONSE_BYTES = 16384
_issuance_slots = asyncio.BoundedSemaphore(4)


class ManagerUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Config:
    url: str
    token: str

    @classmethod
    def load(cls):
        url = os.environ.get("OPENFLUX_MANAGER_URL", "").rstrip("/")
        token = os.environ.get("OPENFLUX_MANAGER_TOKEN", "")
        if not url and not token:
            return None
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path != "/internal/openflux/v1" or parsed.query or parsed.fragment
                or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token)):
            raise ManagerUnavailable("invalid_config")
        return cls(url, token)

    def opaque(self, kind: str, *parts) -> str:
        payload = json.dumps([kind, *parts], separators=(",", ":"), ensure_ascii=True)
        return hmac.new(self.token.encode(), payload.encode(), hashlib.sha256).hexdigest()


async def manager_request(config: Config, method: str, path: str, body=None, *, timeout=55):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout, connect=5)) as client:
            async with client.request(method, config.url + path, json=body, allow_redirects=False,
                                      headers={"Authorization": "Bearer " + config.token}) as response:
                if response.status != 200:
                    raise ManagerUnavailable("controller_unavailable")
                raw = bytearray()
                async for chunk in response.content.iter_chunked(4096):
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise ManagerUnavailable("oversized_response")
                return json.loads(raw)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError):
        # Never leak URLs, headers, helper diagnostics, room identifiers or keys.
        raise ManagerUnavailable("controller_unavailable") from None


def error(status: int, code: str):
    headers = {"Cache-Control": "no-store"}
    if code == "device_blocked":
        headers["X-Deytt-Device-Blocked"] = "1"
    return JSONResponse({"error": code}, status_code=status, headers=headers)


def expiry_timestamp(value) -> int:
    if value is None:
        return int(time.time()) + LEASE_SECONDS
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp())


def eligible(user) -> bool:
    return bool(user and not str(user["subscription_tariff_code"] or "").startswith(("proxy_only", "custom_0_"))
                and _subscription_is_active(user["access_type"], user["blocked_at"], user["subscription_expires_at"]))


def validate_response(data, expiry: int) -> dict:
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("profiles"), list) or len(data["profiles"]) != 1:
        raise ManagerUnavailable("invalid_profile")
    profile = data["profiles"][0]
    if (not isinstance(profile, dict) or profile.get("id") != "openflux:DE" or profile.get("country") != "DE"
            or profile.get("label") != "германия" or type(profile.get("expires_at")) is not int
            or not time.time() < profile["expires_at"] <= expiry
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", str(profile.get("secret", "")))
            or not re.fullmatch(r"deytt-openflux-v1:[0-9a-f]{48}", str(profile.get("context", "")))):
        raise ManagerUnavailable("invalid_profile")
    transports = profile.get("transports")
    if (not isinstance(transports, list) or len(transports) != 1 or not isinstance(transports[0], dict)
            or set(transports[0]) != {"type", "name", "url", "priority"}
            or transports[0].get("type") != "cupsonline" or transports[0].get("name") != "cupsonline"
            or transports[0].get("priority") != 100):
        raise ManagerUnavailable("invalid_transport")
    packed = transports[0].get("url")
    try:
        if not isinstance(packed, str) or not re.fullmatch(r"[A-Za-z0-9_-]{40,512}", packed):
            raise ValueError()
        raw = base64.b64decode(packed + "=" * (-len(packed) % 4), altchars=b"-_", validate=True)
        rooms = json.loads(raw)
        if (not isinstance(rooms, list) or not 1 <= len(rooms) <= 4 or len(set(rooms)) != len(rooms)
                or any(not isinstance(room, str) or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", room) for room in rooms)
                or base64.urlsafe_b64encode(raw).decode().rstrip("=") != packed):
            raise ValueError()
    except (ValueError, TypeError):
        raise ManagerUnavailable("invalid_rooms") from None
    # Explicit whitelist prevents accidental future controller metadata disclosure.
    return {"version": 1, "profiles": [{key: profile[key] for key in
            ("id", "country", "label", "expires_at", "secret", "context", "transports")}]}


async def _read_user(conn, token):
    return await conn.fetchrow("SELECT tg_id, access_type, blocked_at, subscription_expires_at, "
                              "subscription_tariff_code FROM tg_users WHERE sub_token=$1", token)


async def revoke_owner(tg_id: int, token_hash: str | None = None) -> None:
    try:
        config = Config.load()
        if config is None:
            return
        body = {"owner_id": config.opaque("owner", tg_id)}
        if token_hash is not None:
            body["session_id"] = config.opaque("session", token_hash)
        await manager_request(config, "POST", "/revoke", body, timeout=5)
    except ManagerUnavailable:
        logger.warning("OpenFlux revoke deferred to bounded reconciliation/expiry")


async def subscription(token: str, request):
    # Never let optional slow room creation consume the ordinary DB pool.
    # acquire() below completes without yielding when capacity is available.
    if _issuance_slots.locked():
        return error(503, "openflux_unavailable")
    async with _issuance_slots:
        return await _subscription(token, request)


async def _subscription(token: str, request):
    if not is_app_device_request(request):
        return error(401, "app_session_required")
    device = _extract_happ_device_headers(request)
    if not device or device["device_os"].strip().casefold() != "android":
        return error(400, "android_device_required")
    try:
        config = Config.load()
        if config is None:
            return error(503, "openflux_unavailable")
        async with db.connect() as d:
            user = await _read_user(d.conn, token)
            if user is None:
                return error(404, "account_subscription_required")
            tg_id = int(user["tg_id"])
            if not eligible(user):
                await revoke_owner(tg_id)
                return error(403, "subscription_inactive")
            auth_error = await authorize_app_device(d, tg_id, request, claim=False)
            if auth_error is not None:
                return auth_error
            if await _happ_device_is_blocked(d, tg_id, request):
                await revoke_owner(tg_id)
                return error(403, "device_blocked")
            session_hash = hash_session_token(request.headers.get(SESSION_HEADER, ""))
            session = await d.conn.fetchrow("SELECT expires_at FROM tg_app_sessions WHERE token_hash=$1", session_hash)
            current = await d.conn.fetchrow(
                "SELECT hwid, device_model FROM deytt_app_devices WHERE tg_id=$1 AND device_class=$2",
                tg_id, "mobile",
            )
            # Reinstalls on the same phone preserve identity; different devices get their own lease.
            stored_model = " ".join(str((current and current["device_model"]) or "").split()).casefold()
            request_model = " ".join(device["device_model"].split()).casefold()
            same_model = bool(current and stored_model and stored_model == request_model)
            stable_hwid = current["hwid"] if (current and same_model) else device["hwid"]
            device_id = config.opaque("device", tg_id, "mobile", stable_hwid)
            expiry = min(int(time.time()) + LEASE_SECONDS, expiry_timestamp(user["subscription_expires_at"]),
                         expiry_timestamp(session["expires_at"]) if session else 0)
            if expiry < time.time() + 60:
                return error(503, "openflux_unavailable")
            issued = False
            try:
                response = await manager_request(config, "POST", "/lease", {
                    "device_id": device_id, "owner_id": config.opaque("owner", tg_id),
                    "session_id": config.opaque("session", session_hash), "expires_at": expiry})
                issued = True
                response = validate_response(response, expiry)
                # Provisioning can be slow: recheck entitlement and session before enrollment.
                final_user = await _read_user(d.conn, token)
                if not eligible(final_user):
                    return error(403, "subscription_inactive")
                if expiry_timestamp(final_user["subscription_expires_at"]) < response["profiles"][0]["expires_at"]:
                    return error(503, "openflux_unavailable")
                if await _happ_device_is_blocked(d, tg_id, request):
                    return error(403, "device_blocked")
                auth_error = await authorize_app_device(d, tg_id, request, claim=True)
                if auth_error is not None:
                    return auth_error
                await manager_request(config, "POST", "/confirm", {
                    "device_id": device_id, "owner_id": config.opaque("owner", tg_id),
                    "session_id": config.opaque("session", session_hash)}, timeout=5)
                issued = False
                return JSONResponse(response, headers={"Cache-Control": "no-store"})
            finally:
                if issued:
                    with contextlib.suppress(ManagerUnavailable):
                        await manager_request(config, "POST", "/revoke", {"device_id": device_id}, timeout=5)
    except ManagerUnavailable:
        return error(503, "openflux_unavailable")


async def reconcile_once() -> None:
    config = Config.load()
    if config is None:
        return
    response = await manager_request(config, "GET", "/leases", timeout=5)
    leases = response.get("leases") if isinstance(response, dict) else None
    if not isinstance(leases, list) or len(leases) > 4:
        raise ManagerUnavailable("invalid_listing")
    if not leases:
        return
    # No private credentials or raw account/device ids are persisted on the exit.
    # Resolve the at-most-four opaque leases against current authoritative rows.
    async with db._pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT d.tg_id, d.hwid, d.device_class, d.session_token_hash,
                   u.access_type, u.blocked_at, u.subscription_expires_at, u.subscription_tariff_code,
                   s.expires_at AS session_expires_at
            FROM deytt_app_devices d JOIN tg_users u ON u.tg_id=d.tg_id
            JOIN tg_app_sessions s ON s.token_hash=d.session_token_hash AND s.tg_id=d.tg_id
            WHERE d.blocked_at IS NULL AND s.expires_at>NOW()
              AND NOT EXISTS (SELECT 1 FROM happ_devices h
                              WHERE h.tg_id=d.tg_id AND h.hwid=d.hwid AND h.blocked_at IS NOT NULL)
        """)
    valid = {}
    for row in rows:
        if row["device_class"] != "mobile" or not eligible(row):
            continue
        key = (config.opaque("device", row["tg_id"], "mobile", row["hwid"]),
               config.opaque("owner", row["tg_id"]), config.opaque("session", row["session_token_hash"]))
        valid[key] = min(expiry_timestamp(row["subscription_expires_at"]), expiry_timestamp(row["session_expires_at"]))
    for lease in leases:
        if not isinstance(lease, dict) or any(not re.fullmatch(r"[0-9a-f]{64}", str(lease.get(key, ""))) for key in ("device_id", "owner_id", "session_id")):
            raise ManagerUnavailable("invalid_listing")
        # A bounded 90s unconfirmed reservation covers room creation followed by
        # DB enrollment. Logout hooks still revoke these reservations immediately.
        if lease.get("confirmed") is not True:
            continue
        key = tuple(lease[name] for name in ("device_id", "owner_id", "session_id"))
        allowed_until = valid.get(key, 0)
        if type(lease.get("expires_at")) is not int or allowed_until < lease["expires_at"]:
            await manager_request(config, "POST", "/revoke", {"device_id": lease["device_id"]}, timeout=5)


_task = None


async def start() -> None:
    global _task
    if _task is not None:
        return
    try:
        if Config.load() is None:
            return
    except ManagerUnavailable:
        logger.warning("OpenFlux disabled: invalid controller configuration")
        return
    async def loop():
        while True:
            try:
                await reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("OpenFlux reconciliation unavailable; manager lease expiry remains enforced")
            await asyncio.sleep(RECONCILE_SECONDS)
    _task = asyncio.create_task(loop(), name="openflux-entitlement-reconciliation")


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _task
        _task = None
