# -*- coding: utf-8 -*-
"""Общие помощники подписки: время, язык, баннеры и очистка invoice."""

import html
import logging
from datetime import UTC, datetime, timedelta, timezone

from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message
from config import SUPPORT_GROUP_ID

from database import Database

logger = logging.getLogger(__name__)

PAYLOAD_PREFIX = "subscription:"
_pending_invoices: dict[int, int] = {}
_SUPPORT_TIMEZONE = timezone(timedelta(hours=5), "YEKT")
_TELEGRAM_USER_ID_MAX = 0xFFFFFFFFFF


async def send_payment_message(bot, chat_id: int, text: str, **kwargs) -> bool:
    # Website accounts have internal IDs outside Telegram's user ID range.
    if chat_id > _TELEGRAM_USER_ID_MAX:
        return False
    try:
        await bot.send_message(chat_id, text, **kwargs)
    except TelegramAPIError as error:
        logger.info("Уведомление об оплате не доставлено в Telegram (%s)", type(error).__name__)
        return False
    return True


def _utcnow() -> datetime:
    """Return naive UTC to match the existing PostgreSQL TIMESTAMP columns."""
    return datetime.now(UTC).replace(tzinfo=None)


async def _language(tg_id: int) -> str:
    user = await Database.get_user(tg_id)
    return user.get("lang", "ru") if user else "ru"


async def _ensure_promo_user(message: Message) -> None:
    """Restore a missing sales user before promo validation."""
    username = message.from_user.username or "user"
    first_name = message.from_user.first_name or username
    await Database.ensure_sales_user(
        message.from_user.id, username, first_name,
    )


def _tariff_banner(code: str) -> str:
    """Возвращает тематический баннер выбранного тарифа."""
    if code.startswith("custom_") or code == "custom":
        return "tariff-custom"
    return f"tariff-{code}" if code in {
        "start", "plus", "pro", "family", "max", "ultra",
    } else "subscription"


def _format_referral_link(link: str) -> str:
    """Показывает ссылку моноширным inline-кодом без рамки pre-блока."""
    return f"<code>{html.escape(link)}</code>"


async def cleanup_pending_invoice(bot, chat_id: int) -> None:
    message_id = _pending_invoices.pop(chat_id, None)
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        logger.info("Не удалось удалить invoice %s в чате %s", message_id, chat_id)


def _support_value(value) -> str:
    return html.escape(str(value)) if value not in (None, "") else "—"


def _support_user_value(user, profile: dict, field: str):
    value = user.get(field) if isinstance(user, dict) else getattr(user, field, None)
    return value or profile.get(field)


def _support_time(value: datetime | None) -> str:
    value = value or datetime.now(UTC)
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(_SUPPORT_TIMEZONE).strftime("%d.%m.%Y %H:%M:%S YEKT")


async def notify_support_payment(
    bot,
    *,
    event_key: str,
    tg_id: int | None,
    provider: str,
    status: str,
    amount,
    currency: str,
    transaction_id: str,
    purchase: dict | None = None,
    purchase_code: str | None = None,
    product_name: str | None = None,
    user=None,
    paid_at: datetime | None = None,
    commission=None,
) -> bool:
    """Send one verified payment status to the configured support group."""
    profile = {}
    if tg_id is not None:
        try:
            if await Database.fetchrow(
                "SELECT 1 FROM user_actions WHERE tg_id=$1 "
                "AND action_type='payment_support_notified' AND payload=$2 LIMIT 1",
                tg_id,
                event_key,
            ):
                return True
        except Exception:
            logger.exception("Не удалось проверить дубликат уведомления об оплате")
        try:
            profile = await Database.get_user(tg_id) or {}
        except Exception:
            logger.exception("Не удалось получить профиль для уведомления об оплате")

    first_name = _support_user_value(user, profile, "first_name")
    last_name = _support_user_value(user, profile, "last_name")
    username = _support_user_value(user, profile, "username")
    name = " ".join(str(part) for part in (first_name, last_name) if part) or "не указан"
    identity = _support_value(name)
    if username:
        identity += f" (@{_support_value(username)})"

    purchase = purchase or {}
    tariff = purchase.get("tariff") or {}
    lines = [
        f"💳 <b>Оплата: {_support_value(status)}</b>",
        f"Система оплаты: {_support_value(provider)}",
        f"Пользователь: {identity} (ID: <code>{_support_value(tg_id)}</code>)",
        f"Покупка: {_support_value(product_name or purchase_code)}",
    ]
    code = purchase_code or purchase.get("base_code")
    if code:
        lines.append(f"Код покупки: <code>{_support_value(code)}</code>")
    base_code = purchase.get("base_code")
    if base_code and base_code != code:
        lines.append(f"Базовый тариф: <code>{_support_value(base_code)}</code>")
    if tariff.get("months"):
        lines.append(f"Срок тарифа: {_support_value(tariff['months'])} мес.")
    if tariff.get("devices"):
        lines.append(f"Устройства: {_support_value(tariff['devices'])}")
    if tariff.get("awg_quota_gb"):
        lines.append(f"Лимит AWG: {_support_value(tariff['awg_quota_gb'])} ГБ")
    discount = tariff.get("discount_percent")
    original = tariff.get("original_rubles" if currency == "RUB" else "original_stars")
    if discount and original is not None:
        lines.append(
            f"Скидка: {_support_value(discount)}% "
            f"(до скидки: {_support_value(original)} {_support_value(currency)})"
        )
    for key, label in (("proxy_addon", "MTProxy"), ("awg_addon", "Доп. AWG-трафик")):
        addon = purchase.get(key)
        if addon:
            lines.append(
                f"{label}: {_support_value(addon.get('gb'))} ГБ, "
                f"{_support_value(addon.get('months'))} мес."
            )
    expires_at = profile.get("subscription_expires_at")
    if expires_at and tariff.get("kind") != "proxy_only":
        lines.append(f"Доступ до: {_support_time(expires_at)}")
    lines.extend([
        f"Сумма: {_support_value(amount)} {_support_value(currency)}",
        f"Время события: {_support_time(paid_at)}",
        f"Платёж: <code>{_support_value(transaction_id)}</code>",
    ])
    if commission not in (None, 0):
        lines.append(f"Комиссия: {_support_value(commission)} {_support_value(currency)}")

    try:
        await bot.send_message(
            SUPPORT_GROUP_ID,
            "\n".join(lines),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception:
        logger.exception("Не удалось отправить уведомление об оплате в поддержку: %s", event_key)
        return False

    if tg_id is not None:
        try:
            await Database.log_action(tg_id, "payment_support_notified", event_key)
        except Exception:
            logger.exception("Не удалось сохранить уведомление об оплате: %s", event_key)
    return True
