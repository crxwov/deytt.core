# ruff: noqa: F401
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from fastapi.responses import JSONResponse

from app.database import db
from app.logging_config import get_logger

logger = get_logger("tg-miniapp")
from app.tariff_catalog import PRESET_ORDER, resolve_subscription_device_limit

BOT_USERNAME = "deyttbot"  # только для косметических ссылок «открыть бота»

# Telegram user IDs range from 1 to 0xFFFFFFFFFF (core.telegram.org/api/bots/ids).
TELEGRAM_TG_ID_MAX = 0xFFFFFFFFFF
ACTIVE_MEMBER_STATUSES = {"member", "administrator", "creator", "owner"}
ALLOWED_LANGS = ("ru", "en", "uk", "kk")
PAYLOAD_PREFIX = "subscription:"  # helpers.PAYLOAD_PREFIX в uebot
REFERRAL_REWARD_DAYS = 3  # handlers/_auth/start.py
MIN_TICKET_LENGTH = 20  # handlers/_support/tickets.py

_TARIFF_NAME_RE = re.compile(r"^[A-Za-z0-9_.:@\- ]{0,64}$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: Optional[datetime | str]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        # TEXT-колонки (happ_devices.last_seen и пр.) уже хранят ISO-строку
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(status: int, code: str, **extra) -> JSONResponse:
    return JSONResponse({"error": code, **extra}, status_code=status)


def _subscription_is_active(user: dict) -> bool:
    """Зеркало Database.is_subscription_active: blocked/trial-off/premium без срока."""
    if user.get("blocked_at") is not None:
        return False
    access_type = user.get("access_type")
    if access_type not in ("trial", "premium"):
        return False
    expires_at = user.get("subscription_expires_at")
    return expires_at is None or expires_at > _utcnow()


def _active_paid_subscription(user: dict) -> bool:
    """Зеркало tariffs._active_paid_subscription (только premium)."""
    if user.get("access_type") != "premium":
        return False
    expires_at = user.get("subscription_expires_at")
    return expires_at is None or expires_at > _utcnow()


def _subscription_device_limit(user: dict) -> Optional[int]:
    """Shared fallback for old subscription rows without a device snapshot."""
    return resolve_subscription_device_limit(user)


async def _log_action(tg_id: int, action_type: str, payload: str = "") -> None:
    try:
        async with db._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO user_actions (tg_id, action_type, payload) VALUES ($1, $2, $3)",
                tg_id, action_type, (payload or "")[:500],
            )
    except Exception as exc:
        logger.debug("[TG] Failed to record user action %s: %s", action_type, type(exc).__name__)
