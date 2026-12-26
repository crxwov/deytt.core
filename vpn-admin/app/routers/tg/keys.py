"""Ключи: список устройств и сброс (AWG / Happ / all)."""

from __future__ import annotations

import aiohttp

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.config import settings
from app.tariff_catalog import resolve_effective_device_limit
from app.database import db
from app.logging_config import get_logger
from app.routers._shared.app_devices import is_app_device_request
from app.routers._shared.operations import check_rate_limit
from app.routers._shared.subscriptions import _create_happ_deep_link

logger = get_logger("tg-miniapp")

from .common import (
    BOT_USERNAME,
    _TARIFF_NAME_RE,
    _err,
    _iso,
    _subscription_is_active,
)
from .models import HappDeviceRevokeBody, KeysResetBody
from .bot_api import _channel_gate_ok
from .profile import _latest_tariff_name, _origin
from .session import _require_tg_id, _fetch_user

KEY_COUNT_FIELDS = ("generated_awg15", "generated_awg31", "generated_happ", "removed_awg")
KEY_BRIDGE_ERRORS = {
    400: {"bad_scope", "bad_json", "bad_tg_id"},
    403: {"blocked", "subscription_required", "proxy_only", "channel_required"},
    404: {"not_registered"},
    429: {"keys_busy"},
    502: {"keys_unavailable"},
    503: {"channel_check_unavailable", "key_generation_unavailable"},
}


async def _key_action(tg_id: int, action: str, scope: str = "all"):
    """Delegate provisioning to initialized bot runtime; return only counts."""
    if not settings.miniapp_internal_token:
        return _err(503, "miniapp_unavailable")
    url = f"{settings.uebot_callback_base_url.rstrip('/')}/internal/miniapp/keys/{action}"
    payload = {"tg_id": tg_id}
    if action == "reset":
        payload["scope"] = scope
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180)) as session:
            async with session.post(
                url, json=payload,
                headers={"X-Miniapp-Token": settings.miniapp_internal_token},
            ) as response:
                data = await response.json(content_type=None)
                status = response.status
        if not isinstance(data, dict):
            raise RuntimeError("unexpected key bridge response")
        if status != 200 or data.get("ok") is not True:
            error = data.get("error")
            if isinstance(error, str) and error in KEY_BRIDGE_ERRORS.get(status, set()):
                return _err(status, error)
            raise RuntimeError("key bridge rejected action")
        counts = {field: data.get(field) for field in KEY_COUNT_FIELDS}
        if any(type(value) is not int or value < 0 for value in counts.values()):
            raise RuntimeError("unexpected key bridge counts")
        return {"ok": True, **counts}
    except Exception as error:
        logger.error("[TG] key bridge %s failed: %s", action, type(error).__name__)
        return _err(502, "keys_unavailable")


async def _key_action_owner(r: Request, action: str):
    tg_id, error = await _require_tg_id(r)
    if error:
        return None, error
    if not check_rate_limit(f"tg:{tg_id}", f"keys_{action}", limit=2, period=120):
        return None, _err(429, "rate_limited")
    user = await _fetch_user(tg_id)
    if user is None:
        return None, _err(404, "not_registered")
    if user.get("blocked_at") is not None:
        return None, _err(403, "blocked")
    if not _subscription_is_active(user):
        return None, _err(403, "subscription_required")
    if str(user.get("subscription_tariff_code") or "").startswith(("proxy_only", "custom_0_")):
        return None, _err(403, "proxy_only")
    try:
        channel_ok = await _channel_gate_ok(tg_id)
    except Exception as error:
        logger.warning("[TG] key channel check failed: %s", type(error).__name__)
        return None, _err(503, "channel_check_unavailable")
    if not channel_ok:
        return None, _err(403, "channel_required", channel_url=settings.required_channel_url)
    return tg_id, None


def register(router: APIRouter):
    @router.get("/api/tg/keys")
    async def tg_keys(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if not await _channel_gate_ok(tg_id):
            return _err(403, "channel_required", channel_url=settings.required_channel_url)
        sub_token = user.get("sub_token") or ""
        origin = _origin(r)

        async with db._pool.acquire() as conn:
            awg_rows = await conn.fetch(
                "SELECT id, name, created_at, client_pubkey, ip_address FROM clients "
                "WHERE tg_id=$1 AND type IN ('wireguard', 'wireguard31') "
                "AND is_active=1 ORDER BY id",
                tg_id,
            )
            happ_rows = await conn.fetch(
                "SELECT id, device_os, os_version, device_model, last_seen, blocked_at FROM happ_devices "
                "WHERE tg_id=$1 ORDER BY last_seen DESC LIMIT 100",
                tg_id,
            )

        description = await _latest_tariff_name(user)
        if not _TARIFF_NAME_RE.fullmatch(description):
            description = "deytt"
        awg_items = []
        for row in awg_rows:
            awg_items.append({
                "id": int(row["id"]),
                "name": str(row["name"] or ""),
                "ip": str(row["ip_address"] or ""),
                "created_at": _iso(row["created_at"]),
            })
        happ = {
            "available": bool(sub_token) and _subscription_is_active(user),
            "sub_url": f"{origin}/sub/token/{sub_token}" if sub_token else "",
            "deep_link": "",
            "devices": [
                {
                    "id": int(row["id"]),
                    "blocked": row["blocked_at"] is not None,
                    "blocked_at": _iso(row["blocked_at"]),
                    "os": str(row["device_os"] or ""),
                    "os_version": str(row["os_version"] or ""),
                    "model": str(row["device_model"] or ""),
                    "last_seen": _iso(row["last_seen"]),
                }
                for row in happ_rows
            ],
        }
        if happ["available"] and not is_app_device_request(r):
            try:
                happ["deep_link"] = await _create_happ_deep_link(happ["sub_url"])
            except Exception as error:
                logger.warning("[TG] happ deep link failed for %s: %s", tg_id, error)
        happ["copy_url"] = happ["sub_url"]
        return JSONResponse({
            "amneziawg": {
                "active": _subscription_is_active(user),
                "import_url": (
                    f"{origin}/amnezia/token/{sub_token}?version=31&name={description}"
                    if sub_token and _subscription_is_active(user) else ""
                ),
                "clients": awg_items,
            },
            "happ": happ,
            "issue_hint": f"https://t.me/{BOT_USERNAME}",
        })

    @router.post("/api/tg/happ/devices/revoke")
    async def revoke_happ_device(body: HappDeviceRevokeBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "device_revoke", limit=20, period=60):
            return _err(429, "rate_limited")
        async with db._pool.acquire() as conn:
            row = await conn.fetchrow(
                "UPDATE happ_devices SET blocked_at=COALESCE(blocked_at, NOW()) "
                "WHERE id=$1 AND tg_id=$2 RETURNING id, blocked_at",
                body.device_id, tg_id,
            )
        if row is None:
            return _err(404, "device_not_found")
        return {"ok": True, "device_id": int(row["id"]), "blocked": True,
                "blocked_at": _iso(row["blocked_at"]),
                "enforcement": "subscription_refresh", "active_tunnel_terminated": False}

    @router.post("/api/tg/happ/devices/restore")
    async def restore_happ_device(body: HappDeviceRevokeBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "device_restore", limit=20, period=60):
            return _err(429, "rate_limited")
        async with db._pool.acquire() as conn:
            async with conn.transaction():
                # Same owner lock as subscription enrollment serializes slot allocation.
                user = await conn.fetchrow(
                    "SELECT subscription_device_limit, subscription_unlimited_devices, "
                    "subscription_tariff_code, subscription_expires_at, blocked_at, subscription_bonus_devices "
                    "FROM tg_users WHERE tg_id=$1 FOR UPDATE", tg_id,
                )
                if user is None:
                    return _err(404, "not_registered")
                if user["blocked_at"] is not None:
                    return _err(403, "blocked")
                row = await conn.fetchrow(
                    "SELECT id, blocked_at FROM happ_devices "
                    "WHERE id=$1 AND tg_id=$2 FOR UPDATE", body.device_id, tg_id,
                )
                if row is None:
                    return _err(404, "device_not_found")
                if row["blocked_at"] is not None:
                    limit = resolve_effective_device_limit(dict(user))
                    count = await conn.fetchval(
                        "SELECT COUNT(*) FROM happ_devices WHERE tg_id=$1 AND blocked_at IS NULL",
                        tg_id,
                    )
                    if limit is not None and int(count) >= limit:
                        return _err(409, "device_limit_reached", device_limit=limit)
                    await conn.execute(
                        "UPDATE happ_devices SET blocked_at=NULL WHERE id=$1 AND tg_id=$2",
                        body.device_id, tg_id,
                    )
        return {"ok": True, "device_id": body.device_id, "blocked": False,
                "blocked_at": None, "enforcement": "subscription_refresh"}

    @router.post("/api/tg/keys/generate")
    async def tg_keys_generate(r: Request):
        tg_id, error = await _key_action_owner(r, "generate")
        if error:
            return error
        return await _key_action(tg_id, "generate")

    @router.post("/api/tg/keys/reset")
    async def tg_keys_reset(body: KeysResetBody, r: Request):
        if body.scope not in ("all", "happ", "awg"):
            return _err(400, "bad_scope")
        tg_id, error = await _key_action_owner(r, "reset")
        if error:
            return error
        return await _key_action(tg_id, "reset", body.scope)
