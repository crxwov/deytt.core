# -*- coding: utf-8 -*-
"""Фоновый сервис отправки спокойных уведомлений и алертов безопасности."""

import asyncio
import html
import logging
from datetime import datetime, timezone
from typing import Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database import Database

logger = logging.getLogger(__name__)


def device_new_alert_kb(device_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="это я", callback_data=f"dev_ack:{device_id}"),
                InlineKeyboardButton(text="отключить", callback_data=f"dev_block:{device_id}"),
            ]
        ]
    )


def device_inactive_alert_kb(device_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="отключить", callback_data=f"dev_block:{device_id}"),
                InlineKeyboardButton(text="оставить", callback_data=f"dev_keep:{device_id}"),
            ]
        ]
    )


def renew_button_kb(btn_text: str = "продлить") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=btn_text, callback_data="menu_subscription")]
        ]
    )


async def check_and_notify_new_devices(bot) -> int:
    """Оповещает пользователя о подключении нового устройства."""
    new_devices = await Database.get_new_happ_devices_for_alert(hours=2)
    sent_count = 0

    for dev in new_devices:
        tg_id = dev["tg_id"]
        hwid = dev.get("hwid") or str(dev["id"])
        from keyboards.keys import format_device_model_label
        model = format_device_model_label(dev, "ru")

        # Считаем количество активных устройств
        row = await Database.fetchrow(
            "SELECT COUNT(*) AS active_count FROM happ_devices WHERE tg_id = $1 AND blocked_at IS NULL",
            tg_id,
        )
        active_count = int(row["active_count"]) if row else 1

        limit = dev.get("subscription_device_limit")
        if limit:
            limit += dev.get("subscription_bonus_devices") or 0
        limit_str = "∞" if dev.get("subscription_unlimited_devices") else str(limit or 1)

        text = f"подключено новое устройство: {html.escape(model)}. занято {active_count} из {limit_str} устройств."
        kb = device_new_alert_kb(dev["id"])

        try:
            await bot.send_message(tg_id, text, reply_markup=kb)
            await Database.record_notification(tg_id, "new_device", hwid)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Exception as exc:
            logger.debug("[NOTIFY] Не удалось отправить new_device пользователю %s: %s", tg_id, exc)

    return sent_count


async def check_and_notify_inactive_devices(bot) -> int:
    """Предлагает отключить устройство, не активное более 30 дней."""
    inactive_devices = await Database.get_inactive_happ_devices_for_alert(days=30)
    sent_count = 0

    for dev in inactive_devices:
        tg_id = dev["tg_id"]
        hwid = dev.get("hwid") or str(dev["id"])
        model = (dev.get("device_model") or "").strip() or "устройство"

        text = f"устройство {html.escape(model)} не выходило в сеть больше 30 дней. отключить его, чтобы освободить слот?"
        kb = device_inactive_alert_kb(dev["id"])

        try:
            await bot.send_message(tg_id, text, reply_markup=kb)
            await Database.record_notification(tg_id, "inactive_device_30d", hwid)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Exception as exc:
            logger.debug("[NOTIFY] Не удалось отправить inactive_device пользователю %s: %s", tg_id, exc)

    return sent_count


async def check_and_notify_expirations(bot) -> int:
    """Отправляет спокойные напоминания об окончании триала или подписки."""
    candidates = await Database.get_users_for_expiration_alerts()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    sent_count = 0

    for user in candidates:
        tg_id = user["tg_id"]
        access_type = user.get("access_type")
        exp = user.get("subscription_expires_at")
        if not exp:
            continue

        seconds_left = (exp - now).total_seconds()
        notif_type = None
        notif_key = None
        text = None
        btn_text = "продлить"

        if access_type == "trial":
            # За 24 часа (23-25 ч) - только если триал длился больше 1 дня и активирован ранее
            if 23 * 3600 <= seconds_left <= 25 * 3600:
                trial_used_at = user.get("trial_used_at")
                if trial_used_at and (now - trial_used_at).total_seconds() >= 12 * 3600:
                    notif_type = "trial_exp_24h"
                    notif_key = exp.strftime("%Y-%m-%d")
                    text = "пробный период закончится через 24 часа. продлить доступ можно в меню."
                    btn_text = "продлить доступ"
            # За 3 часа (2.5 - 3.5 ч)
            elif 2.5 * 3600 <= seconds_left <= 3.5 * 3600:
                notif_type = "trial_exp_3h"
                notif_key = exp.strftime("%Y-%m-%d-%H")
                text = "до конца пробного периода осталось 3 часа."
                btn_text = "продлить доступ"
            # Истек недавно (-2ч .. 0)
            elif -2 * 3600 <= seconds_left <= 0:
                notif_type = "trial_expired"
                notif_key = exp.strftime("%Y-%m-%d")
                text = "пробный период завершен, доступ приостановлен."
                btn_text = "продлить доступ"
        elif access_type == "premium":
            # За 3 дня (71-73 ч)
            if 71 * 3600 <= seconds_left <= 73 * 3600:
                notif_type = "sub_exp_3d"
                notif_key = exp.strftime("%Y-%m-%d")
                text = "подписка закончится через 3 дня."
                btn_text = "продлить"
            # За 24 часа (23-25 ч)
            elif 23 * 3600 <= seconds_left <= 25 * 3600:
                notif_type = "sub_exp_24h"
                notif_key = exp.strftime("%Y-%m-%d")
                text = "подписка заканчивается завтра."
                btn_text = "продлить"
            # Истек недавно (-2ч .. 0)
            elif -2 * 3600 <= seconds_left <= 0:
                notif_type = "sub_expired"
                notif_key = exp.strftime("%Y-%m-%d")
                text = "подписка закончилась. доступ приостановлен."
                btn_text = "продлить"

        if not notif_type or not text:
            continue

        already_sent = await Database.was_notification_sent(tg_id, notif_type, notif_key)
        if already_sent:
            continue

        try:
            await bot.send_message(tg_id, text, reply_markup=renew_button_kb(btn_text))
            await Database.record_notification(tg_id, notif_type, notif_key)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Exception as exc:
            logger.debug("[NOTIFY] Ошибка отправки expiration alerts %s: %s", tg_id, exc)

    return sent_count


async def check_weekly_poll_schedule(bot) -> int:
    """Запускает еженедельный опрос по воскресеньям в 19:00 MSK (16:00 UTC)."""
    now = datetime.now(timezone.utc)
    # 6 = Sunday, 16:00 UTC = 19:00 MSK
    if now.weekday() != 6 or now.hour != 16:
        return 0

    week_key = now.strftime("%Y-W%W")
    active_users = await Database.get_active_users_for_poll(limit=500)
    sent_count = 0

    from handlers.poll import send_quality_poll_to_user

    for user in active_users:
        tg_id = user["tg_id"]
        already_sent = await Database.was_notification_sent(tg_id, "weekly_poll", week_key)
        if already_sent:
            continue

        ok = await send_quality_poll_to_user(bot, tg_id)
        if ok:
            await Database.record_notification(tg_id, "weekly_poll", week_key)
            sent_count += 1
            await asyncio.sleep(0.05)

    if sent_count > 0:
        logger.info("[POLL] Еженедельный опрос отправлен %d пользователям (неделя %s)", sent_count, week_key)

    return sent_count


async def run_notification_cycle(bot) -> None:
    """Один такт периодических проверок уведомлений."""
    try:
        await check_and_notify_new_devices(bot)
    except Exception as exc:
        logger.debug("[NOTIFY] Error checking new devices: %s", exc)

    try:
        await check_and_notify_inactive_devices(bot)
    except Exception as exc:
        logger.debug("[NOTIFY] Error checking inactive devices: %s", exc)

    try:
        await check_and_notify_expirations(bot)
    except Exception as exc:
        logger.debug("[NOTIFY] Error checking expirations: %s", exc)

    try:
        await check_weekly_poll_schedule(bot)
    except Exception as exc:
        logger.debug("[NOTIFY] Error checking weekly poll: %s", exc)
