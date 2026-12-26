"""Клиенты Bot API: Stars-счета, Platega, getChatMember (обязательный канал)."""

from __future__ import annotations

import aiohttp

from app.config import settings
from app.database import db
from app.logging_config import get_logger

from .common import ACTIVE_MEMBER_STATUSES, PAYLOAD_PREFIX, TELEGRAM_TG_ID_MAX

logger = get_logger("tg-miniapp")

# ── Bot API клиенты (token из env кабинета) ─────────────────────────────────

async def _bot_api(method: str, payload: dict, *, session=None) -> dict | str:
    """Один вызов Bot API; бросает RuntimeError при ошибке ответа."""
    if not settings.bot_token:
        raise RuntimeError("bot token is not configured")
    if session is None:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as client:
            return await _bot_api(method, payload, session=client)
    url = f"https://api.telegram.org/bot{settings.bot_token}/{method}"
    async with session.post(url, json=payload) as response:
        data = await response.json(content_type=None)
    if not isinstance(data, dict) or not data.get("ok"):
        description = data.get("description") if isinstance(data, dict) else str(data)[:200]
        raise RuntimeError(f"telegram {method} failed: {description}")
    return data["result"]


async def _create_stars_invoice(
    code: str, tariff: dict, lang: str, quote_id: str | None = None,
) -> str:
    """Создаёт Stars-счёт, связанный с замороженной покупкой из checkout_quotes."""
    name = str(tariff.get("name") or "deytt")[:32]
    title = f"{name}"[:32]
    description = (
        f"{name}: {tariff.get('devices')} devices"
        + (f" / {tariff.get('months')} months" if tariff.get("months") else "")
    )[:255]
    label = "deytt." if tariff.get("months") else "deytt. devices addon"
    result = await _bot_api("createInvoiceLink", {
        "title": title,
        "description": description,
        "payload": f"{PAYLOAD_PREFIX}q:{quote_id}" if quote_id else f"{PAYLOAD_PREFIX}{code}",
        "provider_token": "",
        "currency": "XTR",
        "prices": [{"label": label, "amount": int(tariff["stars"])}],
    })
    # Telegram createInvoiceLink returns the URL itself, unlike message methods.
    link = result if isinstance(result, str) else str(result.get("url", ""))
    if not link.startswith("https://t.me/"):
        raise RuntimeError("createInvoiceLink returned an unexpected url")
    return link


async def _create_platega_payment(tg_id: int, code: str, lang: str) -> dict:
    """Плательщик живёт в uebot: просим создать платёж его же функцией.

    Внутренний HTTP на 127.0.0.1:8091 защищён общим MINIAPP_INTERNAL_TOKEN;
    callback от Platega бот обрабатывает у себя тем же кодом, что и в чате.
    """
    if not settings.miniapp_internal_token:
        raise RuntimeError("miniapp internal token is not configured")
    url = f"{settings.uebot_callback_base_url.rstrip('/')}/internal/miniapp/platega-checkout"
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            url,
            json={"tg_id": tg_id, "code": code, "lang": lang},
            headers={"X-Miniapp-Token": settings.miniapp_internal_token},
        ) as response:
            data = await response.json(content_type=None)
    if not isinstance(data, dict):
        raise RuntimeError("unexpected platega checkout response")
    if response.status != 200 or not data.get("ok"):
        error = str(data.get("error") or "platega_checkout_failed")[:80]
        raise RuntimeError(error)
    return data


# ── Обязательный канал (middleware бота) ────────────────────────────────────

async def _channel_gate_ok(tg_id: int, *, conn=None) -> bool:
    """True, если канал не требуется либо членство подтверждено (с кэшем бота)."""
    if not settings.required_channel_id or tg_id > TELEGRAM_TG_ID_MAX:
        return True
    if conn is not None:
        row = await conn.fetchrow(
            "SELECT is_member FROM channel_membership_checks "
            "WHERE tg_id=$1 AND checked_at > NOW() - INTERVAL '10 minutes'", tg_id
        )
    else:
        async with db._pool.acquire() as connection:
            row = await connection.fetchrow(
                "SELECT is_member FROM channel_membership_checks "
                "WHERE tg_id=$1 AND checked_at > NOW() - INTERVAL '10 minutes'", tg_id
            )
    if row and row["is_member"]:
        return True
    try:
        member = await _bot_api("getChatMember", {
            "chat_id": settings.required_channel_id,
            "user_id": tg_id,
        })
    except Exception as error:
        logger.warning("[TG] getChatMember failed for %s: %s", tg_id, error)
        return False
    status = str(member.get("status") or "")
    is_member = status in ACTIVE_MEMBER_STATUSES or (
        status == "restricted" and bool(member.get("is_member"))
    )
    if conn is not None:
        await conn.execute(
            "INSERT INTO channel_membership_checks (tg_id, is_member, checked_at) "
            "VALUES ($1, $2, NOW()) "
            "ON CONFLICT (tg_id) DO UPDATE SET is_member=EXCLUDED.is_member, "
            "checked_at=EXCLUDED.checked_at",
            tg_id, is_member,
        )
    else:
        async with db._pool.acquire() as connection:
            await connection.execute(
                "INSERT INTO channel_membership_checks (tg_id, is_member, checked_at) "
                "VALUES ($1, $2, NOW()) "
                "ON CONFLICT (tg_id) DO UPDATE SET is_member=EXCLUDED.is_member, "
                "checked_at=EXCLUDED.checked_at",
                tg_id, is_member,
            )
    return is_member

