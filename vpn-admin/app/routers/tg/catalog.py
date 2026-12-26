"""Каталог оплат: цены, квоты, счета Stars/Platega, статус платежа."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import timezone
from math import ceil
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app import miniapp_pricing
from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.routers._shared.operations import check_rate_limit
from app.security import get_client_ip
from app.turnstile import GATE_COOKIE, gate_cookie_is_valid
from app.tariff_prices import load_catalog
from app.tariff_catalog import (
    AWG_ADDON_GB_MAX,
    AWG_ADDON_GB_STEP,
    AWG_BASE_GB,
    CUSTOM_MAX_DEVICES,
    PRICING_CUTOVER_AT,
    PROXY_ADDON_GB_MAX,
    PROXY_ADDON_GB_STEP,
    awg_addon_quote,
    current_max_months,
    encode_awg_addon,
    encode_proxy_addon,
    is_renewal_pricing_active,
    proxy_addon_quote,
    renewal_price_catalog,
)

from .bot_api import _channel_gate_ok, _create_platega_payment, _create_stars_invoice
from .common import (
    PRESET_ORDER,
    REFERRAL_REWARD_DAYS,
    _active_paid_subscription,
    _err,
    _subscription_device_limit,
    _utcnow,
)
from .models import CheckoutBody
from .session import GUEST_TG_ID_MIN, _require_tg_id, _fetch_user, _create_session

logger = get_logger("tg-miniapp")

# ── Checkout: те же коды, что генерируют кнопки бота ──────────────────────

def _guest_tg_id(email: str) -> int:
    identity_hash = int(hashlib.sha256(f"guest:{email}".encode("utf-8")).hexdigest()[:12], 16)
    return GUEST_TG_ID_MIN + identity_hash


async def _user_has_paid(tg_id: int) -> bool:
    if db._pool is None:
        return False
    async with db._pool.acquire() as conn:
        row = await conn.fetchval(
            "SELECT 1 FROM payments WHERE tg_id=$1 AND reversed_at IS NULL LIMIT 1",
            tg_id,
        )
    return bool(row)


async def _resolve_checkout_code(
    tg_id: int, user: dict, body: CheckoutBody, price_catalog: dict | None = None,
) -> tuple[str, dict, Optional[JSONResponse]]:
    """Строит payload-код так же, как кнопки бота, и валидирует состояние."""
    if body.kind not in ("preset", "custom", "proxy") and (body.proxy_gb or body.awg_extra_gb):
        return "", {}, _err(400, "addons_unavailable")
    if body.kind == "preset":
        code = (body.plan or "").strip().lower()
        if code not in PRESET_ORDER:
            return "", {}, _err(400, "bad_plan")
        if _active_paid_subscription(user):
            return "", {}, _err(409, "subscription_active_extend_only")
        base = miniapp_pricing.resolve_tariff(code, price_catalog)
        code += encode_awg_addon(body.awg_extra_gb, base["months"]) + encode_proxy_addon(
            body.proxy_gb, base["months"]
        )
    elif body.kind == "custom":
        if not body.devices or not body.months:
            return "", {}, _err(400, "bad_custom_params")
        if _active_paid_subscription(user):
            return "", {}, _err(409, "subscription_active_extend_only")
        code = miniapp_pricing.custom_purchase_code(
            body.devices, body.months, body.proxy_gb, body.awg_extra_gb
        )
    elif body.kind == "proxy":
        if not body.months or not body.proxy_gb or body.awg_extra_gb:
            return "", {}, _err(400, "bad_proxy_params")
        code = miniapp_pricing.custom_purchase_code(0, body.months, body.proxy_gb)
    elif body.kind == "add_time":
        if not _active_paid_subscription(user) or user.get("subscription_expires_at") is None:
            return "", {}, _err(409, "extend_unavailable")
        devices = _subscription_device_limit(user)
        if devices is None:
            return "", {}, _err(409, "unlimited_devices_plan")
        if not body.months:
            return "", {}, _err(400, "bad_custom_params")
        code = f"custom_add_time_{devices}_{body.months}"
    elif body.kind == "add_devices":
        if not _active_paid_subscription(user) or user.get("subscription_expires_at") is None:
            return "", {}, _err(409, "extend_unavailable")
        current = _subscription_device_limit(user)
        expires_at = user["subscription_expires_at"]
        if current is None:
            return "", {}, _err(409, "unlimited_devices_plan")
        if not body.extra:
            return "", {}, _err(400, "bad_custom_params")
        target = current + body.extra
        if target > CUSTOM_MAX_DEVICES:
            return "", {}, _err(400, "devices_max")
        days = max(1, ceil((expires_at - _utcnow()).total_seconds() / 86400))
        code = f"custom_add_devices_{current}_{target}_{days}"
    elif body.kind == "upgrade":
        if not _active_paid_subscription(user) or user.get("subscription_expires_at") is None:
            return "", {}, _err(409, "extend_unavailable")
        current = _subscription_device_limit(user)
        if current is None:
            return "", {}, _err(409, "unlimited_devices_plan")
        extra, months = body.extra or 0, body.months or 0
        if not extra and not months:
            return "", {}, _err(400, "bad_custom_params")
        target = current + extra
        if target > CUSTOM_MAX_DEVICES:
            return "", {}, _err(400, "devices_max")
        days = max(1, ceil((user["subscription_expires_at"] - _utcnow()).total_seconds() / 86400))
        code = f"custom_upgrade_{current}_{target}_{days}_{months}"
    else:
        return "", {}, _err(400, "bad_kind")
    first_month_eligible = not _active_paid_subscription(user) and not await _user_has_paid(tg_id)
    purchase = miniapp_pricing.resolve_purchase(
        code, price_catalog, first_month_eligible=first_month_eligible,
    ) if code else None
    if not purchase:
        return "", {}, _err(400, "payment_unavailable")
    tariff = dict(purchase["tariff"])
    tariff["name"] = miniapp_pricing.purchase_display_name(purchase)
    if purchase["proxy_addon"]:
        tariff["proxy_addon"] = purchase["proxy_addon"]
    discount_until = user.get("promo_discount_expires_at")
    if discount_until and discount_until.tzinfo is None:
        discount_until = discount_until.replace(tzinfo=timezone.utc)
    now = _utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    percent = int(user.get("promo_discount_percent") or 0) if discount_until and discount_until > now else 0
    tariff = miniapp_pricing.apply_discount(tariff, percent)
    return code, tariff, None


async def _current_price_catalog() -> tuple[dict | None, Optional[JSONResponse]]:
    try:
        stored = await load_catalog()
    except Exception as exc:
        logger.warning("[TG] tariff catalog read failed: %s", type(exc).__name__)
        return None, _err(503, "tariffs_unavailable")
    if stored is None and db._pool is not None:
        return None, _err(503, "tariffs_unavailable")
    return (stored["prices"] if stored else None), None




def register(router: APIRouter):
    @router.get("/api/tg/tariffs")
    async def tg_tariffs():
        price_catalog, error = await _current_price_catalog()
        if error:
            return error
        custom_prices = {
            str(devices): price_catalog["custom"][str(devices)]
            if price_catalog else miniapp_pricing.CUSTOM_TARIFFS_BY_DEVICES[devices]
            for devices in range(1, CUSTOM_MAX_DEVICES + 1)
        }
        return {
            "tariffs": miniapp_pricing.tariff_catalog_public(price_catalog),
            "custom": {
                "min_devices": 1, "max_devices": CUSTOM_MAX_DEVICES,
                "min_months": 1, "max_months": current_max_months(),
                "prices": custom_prices,
                "renewal_prices": renewal_price_catalog()["custom"],
            },
            "renewal_pricing_active": is_renewal_pricing_active(),
            "pricing_cutover_at": PRICING_CUTOVER_AT.isoformat(),
            "renewal_prices": renewal_price_catalog(),
            "addons": {
                "proxy": {
                    "min_gb": 0, "max_gb": PROXY_ADDON_GB_MAX,
                    "step_gb": PROXY_ADDON_GB_STEP,
                    "monthly_10gb": proxy_addon_quote(PROXY_ADDON_GB_STEP, 1),
                },
                "awg": {
                    "base_gb": AWG_BASE_GB,
                    "min_gb": 0, "max_gb": AWG_ADDON_GB_MAX,
                    "step_gb": AWG_ADDON_GB_STEP,
                    "monthly_10gb": awg_addon_quote(AWG_ADDON_GB_STEP, 1),
                },
            },
            "referral_reward_days": REFERRAL_REWARD_DAYS,
        }

    @router.get("/api/tg/quote")
    async def tg_quote(r: Request, kind: str, plan: str = "",
                       devices: int = Query(default=0, ge=0, le=CUSTOM_MAX_DEVICES),
                       months: int = Query(default=0, ge=0, le=36),
                       extra: int = Query(default=0, ge=0, le=CUSTOM_MAX_DEVICES),
                       proxy_gb: int = Query(default=0, ge=0, le=200, multiple_of=10),
                       awg_extra_gb: int = Query(default=0, ge=0, le=200, multiple_of=10)):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        price_catalog, error = await _current_price_catalog()
        if error:
            return error
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        body = CheckoutBody(
            kind=kind, plan=plan or None, devices=devices or None,
            months=months or None, extra=extra or None,
            proxy_gb=proxy_gb, awg_extra_gb=awg_extra_gb,
        )
        code, tariff, error = await _resolve_checkout_code(
            tg_id, user, body, price_catalog=price_catalog,
        )
        if error:
            return error
        return {"code": code, "name": tariff["name"], "rubles": tariff["rubles"],
                "stars": tariff["stars"], "months": tariff["months"],
                "devices": tariff["devices"], "kind": body.kind,
                "proxy_addon": tariff.get("proxy_addon"),
                "awg_addon": tariff.get("awg_addon"),
                "awg_quota_gb": tariff.get("awg_quota_gb")
                if body.kind in ("preset", "custom") else None,
                "discount_percent": int(tariff.get("discount_percent") or 0)}

    @router.post("/api/tg/checkout")
    async def tg_checkout(body: CheckoutBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        is_guest_checkout = False
        guest_email = ""
        if error:
            if body.method == "platega":
                client_ip = get_client_ip(r)
                if not check_rate_limit(f"ip:{client_ip}", "guest_checkout", limit=10, period=300):
                    return _err(429, "rate_limited")
                if settings.turnstile_secret and not gate_cookie_is_valid(r.cookies.get(GATE_COOKIE, ""), settings.turnstile_secret):
                    return _err(403, "captcha_required")
                email_clean = (body.email or "").strip().lower()
                if not email_clean or "@" not in email_clean:
                    guest_token = (r.headers.get("X-Guest-ID") or "").strip().lower()
                    if not re.fullmatch(r"[a-z0-9_-]{8,64}", guest_token):
                        guest_token = secrets.token_hex(12)
                    email_clean = f"web_{guest_token}@deytt.space"
                tg_id = _guest_tg_id(email_clean)
                async with db._pool.acquire() as conn:
                    exists = await conn.fetchval(
                        "SELECT 1 FROM tg_users WHERE tg_id=$1 OR LOWER(email)=$2",
                        tg_id, email_clean,
                    )
                if exists:
                    return _err(409, "account_exists")
                is_guest_checkout = True
                guest_email = email_clean
            else:
                return error

        price_catalog, error = await _current_price_catalog()
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "checkout", limit=12, period=60):
            return _err(429, "rate_limited")
        if is_guest_checkout:
            user = {"tg_id": tg_id, "lang": "ru", "access_type": "none", "blocked_at": None}
        else:
            user = await _fetch_user(tg_id)
            if user is None:
                return _err(404, "not_registered")
            if user.get("blocked_at") is not None:
                return _err(403, "blocked")
        if body.method != "platega" and not await _channel_gate_ok(tg_id):
            return _err(403, "channel_required", channel_url=settings.required_channel_url)

        code, tariff, error = await _resolve_checkout_code(
            tg_id, user, body, price_catalog=price_catalog,
        )
        if error:
            return error
        lang = user.get("lang") or "ru"

        if body.method == "stars":
            if not settings.bot_token:
                return _err(503, "miniapp_unavailable")
            try:
                first_month_eligible = not _active_paid_subscription(user) and not await _user_has_paid(tg_id)
                purchase = miniapp_pricing.resolve_purchase(
                    code, price_catalog, first_month_eligible=first_month_eligible,
                )
                if not purchase:
                    return _err(400, "checkout_unavailable")
                purchase["tariff"] = dict(tariff)
                quote_id = secrets.token_urlsafe(18)
                await db.execute(
                    "INSERT INTO checkout_quotes "
                    "(quote_id, tg_id, provider, purchase_code, purchase_snapshot) "
                    "VALUES ($1, $2, $3, $4, $5::jsonb)",
                    [quote_id, tg_id, "stars", code,
                     json.dumps(purchase, separators=(",", ":"), allow_nan=False)],
                )
                invoice_url = await _create_stars_invoice(code, tariff, lang, quote_id=quote_id)
            except Exception as error_body:
                logger.error("[TG] createInvoiceLink failed for %s: %s", tg_id, error_body)
                return _err(502, "checkout_unavailable")
            return {"method": "stars", "invoice_url": invoice_url, "code": code,
                    "stars": tariff["stars"]}

        if body.method == "platega":
            if is_guest_checkout:
                # Use a fresh random guest id if the derived id collided concurrently.
                async with db._pool.acquire() as conn:
                    inserted = await conn.fetchval(
                        "INSERT INTO tg_users (tg_id, username, first_name, registered_at, role, access_type, lang, last_activity) "
                        "VALUES ($1, $2, $3, NOW(), 'user', 'none', 'ru', NOW()) "
                        "ON CONFLICT (tg_id) DO NOTHING RETURNING tg_id",
                        tg_id, guest_email.split("@")[0][:32], "Web User",
                    )
                if inserted is None:
                    return _err(409, "account_exists")
            try:
                data = await _create_platega_payment(tg_id, code, lang)
            except Exception as error_body:
                logger.error("[TG] platega checkout failed for %s: %s", tg_id, error_body)
                if is_guest_checkout:
                    async with db._pool.acquire() as conn:
                        await conn.execute(
                            "DELETE FROM tg_users WHERE tg_id=$1 AND access_type='none'",
                            tg_id,
                        )
                return _err(502, "checkout_unavailable")
            resp = {
                "method": "platega",
                "pay_url": data.get("pay_url", ""),
                "external_id": data.get("external_id", ""),
                "rubles": data.get("amount", tariff["rubles"]),
                "code": code,
            }
            if is_guest_checkout:
                resp["token"] = await _create_session(
                    tg_id, int(time.time()), auth_method="guest_checkout"
                )
            return resp

        return _err(400, "bad_method")

    @router.get("/api/tg/payment-status")
    async def tg_payment_status(r: Request, external_id: str):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "payment_status", limit=60, period=60):
            return _err(429, "rate_limited")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", external_id or ""):
            return _err(400, "bad_id")
        async with db._pool.acquire() as conn:
            row = await conn.fetchval(
                "SELECT 1 FROM payments "
                "WHERE tg_id=$1 AND telegram_charge_id = 'platega:' || $2 "
                "AND reversed_at IS NULL",
                tg_id, external_id,
            )
        return {"status": "paid" if row else "pending"}
