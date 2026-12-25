"""Промокоды: атомарный redeem и маршруты /promo, /referral."""

from __future__ import annotations

import logging
import re
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import miniapp_pricing
from app.database import db
from app.routers._shared.operations import check_rate_limit
from app.security import get_client_ip

from .bot_api import _bot_api
from .common import (
    BOT_USERNAME,
    REFERRAL_REWARD_DAYS,
    _err,
    _log_action,
    )
from .models import PromoBody
from .profile import _profile_response
from .session import TELEGRAM_TG_ID_MAX, _require_tg_id, _fetch_user

logger = logging.getLogger(__name__)

# shortcut: hardcoded per-promo message; move to a promo_codes column if more promos need custom notifications
PROMO_ACTIVATION_NOTIFICATIONS = {
    "samplepromo2026": "promo activated",
}

# ── Промокоды: порт Database.redeem_promo_code (uebot/_database/promos.py) ──

PROMO_CODE_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}", re.ASCII)
PROMO_MAX_FAILED_ATTEMPTS = 5
PROMO_ATTEMPT_WINDOW_MINUTES = 15
PROMO_MAX_REWARD_MONTHS = 120


def _normalize_promo_code(raw_code: str) -> Optional[str]:
    if not isinstance(raw_code, str):
        return None
    code = raw_code.strip().lower()
    return code if PROMO_CODE_PATTERN.fullmatch(code) else None


async def _record_failed_promo_attempt(conn, tg_id: int) -> str:
    is_blocked = await conn.fetchval(
        "INSERT INTO promo_code_attempts "
        "(tg_id, failed_count, window_started_at, blocked_until) "
        "VALUES ($1, 1, NOW(), NULL) "
        "ON CONFLICT (tg_id) DO UPDATE SET "
        "failed_count = CASE WHEN promo_code_attempts.window_started_at <= "
        "NOW() - ($2::double precision * INTERVAL '1 minute') THEN 1 "
        "ELSE promo_code_attempts.failed_count + 1 END, "
        "window_started_at = CASE WHEN promo_code_attempts.window_started_at <= "
        "NOW() - ($2::double precision * INTERVAL '1 minute') THEN NOW() "
        "ELSE promo_code_attempts.window_started_at END, "
        "blocked_until = CASE WHEN "
        "(CASE WHEN promo_code_attempts.window_started_at <= "
        "NOW() - ($2::double precision * INTERVAL '1 minute') THEN 1 "
        "ELSE promo_code_attempts.failed_count + 1 END) >= $3 "
        "THEN NOW() + ($2::double precision * INTERVAL '1 minute') ELSE NULL END "
        "RETURNING failed_count >= $3",
        tg_id, PROMO_ATTEMPT_WINDOW_MINUTES, PROMO_MAX_FAILED_ATTEMPTS,
    )
    return "promo_rate_limited" if is_blocked else "promo_invalid"


async def _redeem_promo(tg_id: int, raw_code: str) -> dict:
    """Тот же атомарный redeem, что в боте; награды начисляются им идентично."""
    code = _normalize_promo_code(raw_code)
    if code is None:
        return {"ok": False, "error": "promo_invalid"}
    async with db._pool.acquire() as conn:
        async with conn.transaction():
            user = await conn.fetchrow(
                "SELECT tg_id FROM tg_users WHERE tg_id=$1 FOR UPDATE", tg_id
            )
            if not user:
                return {"ok": False, "error": "promo_invalid"}
            attempt = await conn.fetchrow(
                "SELECT blocked_until > NOW() AS is_blocked "
                "FROM promo_code_attempts WHERE tg_id=$1 FOR UPDATE",
                tg_id,
            )
            if attempt and attempt["is_blocked"]:
                return {"ok": False, "error": "promo_rate_limited"}
            promo = await conn.fetchrow(
                "SELECT id, reward_type, reward_value, reward_tariff_code, "
                "discount_percent, expires_at, "
                "max_uses, used_count, is_active "
                "FROM promo_codes WHERE LOWER(code)=$1 "
                "AND (expires_at IS NULL OR expires_at > NOW()) FOR UPDATE",
                code,
            )
            if not promo or not promo["is_active"]:
                return {"ok": False, "error": await _record_failed_promo_attempt(conn, tg_id)}
            if promo["max_uses"] is not None and promo["used_count"] >= promo["max_uses"]:
                return {"ok": False, "error": await _record_failed_promo_attempt(conn, tg_id)}

            reward_type = promo["reward_type"]
            reward_value = promo["reward_value"]
            reward_tariff_code = promo["reward_tariff_code"]
            discount_percent = int(promo.get("discount_percent") or 0) if hasattr(promo, "get") else int(promo["discount_percent"] or 0)
            tariff = None
            if reward_type == "months" and not (
                isinstance(reward_value, int) and 1 <= reward_value <= PROMO_MAX_REWARD_MONTHS
            ):
                return {"ok": False, "error": "promo_invalid"}
            if reward_type == "days" and not (
                isinstance(reward_value, int) and 1 <= reward_value <= 365
            ):
                return {"ok": False, "error": "promo_invalid"}
            if reward_type in {"tariff", "trial_discount"}:
                tariff = miniapp_pricing.TARIFFS.get(str(reward_tariff_code or "").lower())
                if not tariff:
                    return {"ok": False, "error": "promo_invalid"}
            elif reward_type not in {"months", "days", "unlimited", "discount"}:
                return {"ok": False, "error": "promo_invalid"}

            if reward_type in {"discount", "trial_discount"}:
                if (
                    not 1 <= discount_percent <= 90
                    or promo["expires_at"] is None
                    or (
                        reward_type == "trial_discount"
                        and (reward_tariff_code not in {"family", "ultra"} or reward_value != 14)
                    )
                ):
                    return {"ok": False, "error": "promo_invalid"}

            redemption_id = await conn.fetchval(
                "INSERT INTO promo_code_redemptions (promo_code_id, tg_id) "
                "VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING id",
                promo["id"], tg_id,
            )
            if redemption_id is None:
                return {"ok": False, "error": "promo_already_used"}

            if reward_type == "trial_discount":
                updated_user = await conn.fetchval(
                    "UPDATE tg_users SET access_type='premium', "
                    "subscription_expires_at=CASE WHEN access_type='premium' AND subscription_expires_at IS NULL "
                    "THEN NULL ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) "
                    "+ ($4::int * INTERVAL '1 day') END, subscription_tariff_code=$2, "
                    "subscription_device_limit=$3, subscription_traffic_limit_bytes=NULL, "
                    "subscription_unlimited_devices=FALSE, "
                    "subscription_traffic_used_bytes=0, subscription_traffic_used_rx_bytes=0, "
                    "subscription_traffic_used_tx_bytes=0, subscription_traffic_period_started_at=NOW(), "
                    "subscription_started_at=COALESCE(subscription_started_at, NOW()), "
                    "promo_discount_percent=$5, promo_discount_expires_at=$6 "
                    "WHERE tg_id=$1 RETURNING tg_id",
                    tg_id, reward_tariff_code, tariff["devices"], reward_value,
                    discount_percent, promo["expires_at"],
                )
                result_key = "promo_applied_trial_discount"
            elif reward_type == "discount":
                updated_user = await conn.fetchval(
                    "UPDATE tg_users SET promo_discount_percent=$2, promo_discount_expires_at=$3 "
                    "WHERE tg_id=$1 RETURNING tg_id",
                    tg_id, discount_percent, promo["expires_at"],
                )
                result_key = "promo_applied_discount"
            elif reward_type == "unlimited":
                updated_user = await conn.fetchval(
                    "UPDATE tg_users SET access_type='premium', subscription_expires_at=NULL, "
                    "subscription_tariff_code=NULL, subscription_device_limit=NULL, "
                    "subscription_traffic_limit_bytes=NULL, subscription_traffic_used_bytes=0, "
                    "subscription_traffic_used_rx_bytes=0, subscription_traffic_used_tx_bytes=0, "
                    "subscription_traffic_period_started_at=NOW() "
                    "WHERE tg_id=$1 RETURNING tg_id",
                    tg_id,
                )
                result_key = "promo_applied_unlimited"
            elif reward_type == "tariff":
                updated_user = await conn.fetchval(
                    "UPDATE tg_users SET access_type='premium', subscription_expires_at="
                    "CASE WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                    "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + "
                    "($4::int * INTERVAL '1 month') END, "
                    "subscription_tariff_code=$2, subscription_device_limit=$3, "
                    "subscription_traffic_limit_bytes=NULL, subscription_traffic_used_bytes=0, "
                    "subscription_traffic_used_rx_bytes=0, subscription_traffic_used_tx_bytes=0, "
                    "subscription_traffic_period_started_at=NOW(), "
                    "subscription_started_at=COALESCE(subscription_started_at, NOW()) "
                    "WHERE tg_id=$1 RETURNING tg_id",
                    tg_id, reward_tariff_code, tariff["devices"], tariff["months"],
                )
                result_key = "promo_applied_tariff"
            elif reward_type == "days":
                updated_user = await conn.fetchval(
                    "UPDATE tg_users SET access_type='premium', subscription_expires_at="
                    "CASE WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                    "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + "
                    "($2::int * INTERVAL '1 day') END "
                    "WHERE tg_id=$1 RETURNING tg_id",
                    tg_id, reward_value,
                )
                result_key = "promo_applied_days"
            else:
                updated_user = await conn.fetchval(
                    "UPDATE tg_users SET access_type='premium', subscription_expires_at="
                    "CASE WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                    "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + "
                    "($2::int * INTERVAL '1 month') END "
                    "WHERE tg_id=$1 RETURNING tg_id",
                    tg_id, reward_value,
                )
                result_key = "promo_applied_months"

            if updated_user is None:
                raise RuntimeError("user vanished during promo activation")
            await conn.execute(
                "UPDATE promo_codes SET used_count=used_count + 1 WHERE id=$1", promo["id"]
            )
            await conn.execute("DELETE FROM promo_code_attempts WHERE tg_id=$1", tg_id)
    await _log_action(tg_id, "promo_redeem", result_key)
    return {"ok": True, "result": result_key}




def register(router: APIRouter):
    @router.get("/api/tg/promo/check")
    async def tg_promo_check(code: str, r: Request):
        # shortcut: these limits are per process; use shared storage before scaling workers.
        if not check_rate_limit(get_client_ip(r), "promo_check", limit=5, period=900):
            return _err(429, "promo_rate_limited")
        if not check_rate_limit("global", "promo_check", limit=150, period=900):
            return _err(429, "promo_rate_limited")
        normalized = _normalize_promo_code(code)
        if not normalized:
            return _err(404, "promo_invalid")
        async with db._pool.acquire() as conn:
            promo = await conn.fetchrow(
                "SELECT reward_type, discount_percent, expires_at, max_uses, used_count, is_active "
                "FROM promo_codes WHERE LOWER(code)=$1 "
                "AND (expires_at IS NULL OR expires_at > NOW())",
                normalized,
            )
            if (not promo or not promo["is_active"]
                or (promo["max_uses"] is not None and promo["used_count"] >= promo["max_uses"])
                or promo["reward_type"] not in {"discount", "trial_discount"}):
                return _err(404, "promo_invalid")
            percent = int(promo["discount_percent"] or 0)
            return JSONResponse({"ok": True, "discount_percent": percent, "code": normalized.upper()})

    @router.post("/api/tg/promo")
    async def tg_promo(body: PromoBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")
        result = await _redeem_promo(tg_id, body.code)
        if result.get("ok"):
            notification_text = PROMO_ACTIVATION_NOTIFICATIONS.get(_normalize_promo_code(body.code) or "")
            if notification_text and 1 <= tg_id <= TELEGRAM_TG_ID_MAX:
                try:
                    await _bot_api("sendMessage", {"chat_id": tg_id, "text": notification_text})
                except Exception as error:
                    logger.info(
                        "Promo activation notification failed for tg_id=%s (%s)",
                        tg_id,
                        type(error).__name__,
                    )
            refreshed = await _fetch_user(tg_id)
            result["profile_response"] = await _profile_response(refreshed)
            return JSONResponse(result)
        return JSONResponse(result, status_code=200)

    @router.get("/api/tg/referral")
    async def tg_referral(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        async with db._pool.acquire() as conn:
            count = await conn.fetchval(
                "SELECT COUNT(*) FROM referrals WHERE inviter_tg_id=$1", tg_id
            )
        return JSONResponse({
            "link": f"https://t.me/{BOT_USERNAME}?start=ref_{tg_id}",
            "count": int(count or 0),
            "reward_days": REFERRAL_REWARD_DAYS,
        })

