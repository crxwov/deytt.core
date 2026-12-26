"""Сборка профиля и устройств пользователя для кабинета."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Request

from app.config import settings
from app.database import db
from app.tariff_catalog import (
    resolve_effective_device_limit,
    resolve_subscription_tariff_code,
    resolve_subscription_tariff_name,
)

from .bot_api import _channel_gate_ok
from .common import (
    _active_paid_subscription,
    _iso,
    _subscription_device_limit,
    _subscription_is_active,
    _utcnow,
)

# ── Сборка ответов ──────────────────────────────────────────────────────────

async def _used_devices(tg_id: int, *, conn=None) -> dict:
    if conn is None:
        async with db._pool.acquire() as connection:
            return await _used_devices(tg_id, conn=connection)
    rows = await conn.fetch(
        "SELECT type, COUNT(*) AS count FROM clients "
        "WHERE tg_id=$1 AND is_active=1 GROUP BY type",
        tg_id,
    )
    happ_row = await conn.fetchval(
        "SELECT COUNT(*) FROM (SELECT 1 FROM happ_devices WHERE tg_id=$1 AND blocked_at IS NULL "
        "GROUP BY hwid) uniq",
        tg_id,
    )
    counts = {str(row["type"]): int(row["count"]) for row in rows}
    awg = counts.get("wireguard", 0) + counts.get("wireguard31", 0)
    happ = counts.get("hysteria", 0) + counts.get("multi", 0)
    return {"awg": awg, "happ": happ, "total": awg + happ, "happ_devices": int(happ_row or 0)}


async def _latest_tariff_name(user: dict) -> str:
    """Name the current entitlement from its effective device limit."""
    return resolve_subscription_tariff_name(user)


def _registration_metadata(value) -> tuple[str | None, int | None]:
    """Actual account age, not VPN uptime or inferred subscription duration."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None, None
    if not isinstance(value, datetime):
        return None, None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    elapsed = _utcnow().replace(tzinfo=timezone.utc) - value
    return _iso(value), max(0, elapsed.days)


def _profile_payload(user: dict, *, channel_ok: bool = True) -> dict:
    active = _subscription_is_active(user)
    paid = _active_paid_subscription(user)
    expires_at = user.get("subscription_expires_at")
    device_limit = _subscription_device_limit(user)
    registered_at, service_days = _registration_metadata(user.get("registered_at"))
    tariff_code = (
        resolve_subscription_tariff_code(user)
        if (user.get("subscription_tariff_code")
            or user.get("subscription_device_limit") is not None
            or user.get("subscription_unlimited_devices")
            or (active and device_limit is None))
        else None
    )
    return {
        "tg_id": user["tg_id"],
        "username": user.get("username") or "",
        "first_name": user.get("first_name") or "",
        "email": user.get("email") or "",
        "registered_at": registered_at,
        "service_days": service_days,
        "lang": user.get("lang") or "ru",
        "ui_theme": user.get("ui_theme") or "theme3",
        "blocked": user.get("blocked_at") is not None,
        "sub_token": user.get("sub_token") if (active and channel_ok) else None,
        "channel_required": not channel_ok,
        "channel_url": (settings.required_channel_url or "") if not channel_ok else "",
        "subscription": {
            "active": active,
            "paid_active": paid,
            "access_type": user.get("access_type") or "none",
            "tariff_code": tariff_code,
            "expires_at": _iso(expires_at),
            "unlimited_time": bool(paid) and expires_at is None,
            "unlimited_devices": bool(
                user.get("subscription_unlimited_devices") or (active and device_limit is None)
            ),
            "device_limit": device_limit,
            "effective_device_limit": resolve_effective_device_limit(user),
            "traffic_limit_bytes": user.get("subscription_traffic_limit_bytes"),
            "traffic_used_bytes": user.get("subscription_traffic_used_bytes"),
        },
    }


async def _profile_response(user: dict, *, conn=None) -> dict:
    if conn is None:
        async with db._pool.acquire() as connection:
            return await _profile_response(user, conn=connection)
    used = await _used_devices(user["tg_id"], conn=conn)
    channel_ok = await _channel_gate_ok(user["tg_id"], conn=conn)
    profile = _profile_payload(user, channel_ok=channel_ok)
    subscription = profile["subscription"]
    # Match Subscription-Userinfo: aggregate the same active client counters.
    # The separate traffic_used_bytes field remains the subscription quota counter.
    total = await conn.fetchval(
        "SELECT COALESCE(SUM(t.rx_total_bytes + t.tx_total_bytes), 0) "
        "FROM client_traffic_counters t JOIN clients c ON c.id=t.client_id "
        "WHERE c.tg_id=$1 AND c.is_active=1",
        user["tg_id"],
    )
    subscription["traffic_total_bytes"] = int(total or 0)
    subscription["devices_used"] = used["happ_devices"]
    subscription["tariff_name"] = await _latest_tariff_name(user) if (
        subscription["paid_active"] or subscription["access_type"] == "trial"
    ) else None
    return {"profile": profile, "devices": used}


def _origin(request: Request) -> str:
    host = (getattr(settings, "happ_subscription_host", "").strip() or "").split(":")[0]
    if host:
        return f"https://{host}"
    return str(request.base_url).rstrip("/")
