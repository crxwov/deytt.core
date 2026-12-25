# -*- coding: utf-8 -*-
"""Рассылка обновлений приложения deytt./connect с таргетингом кнопок по платформе пользователя."""

import asyncio
import logging
from typing import Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database import Database

logger = logging.getLogger(__name__)

DEFAULT_APK_URL = "https://deytt.space/connect/releases/app-universal-release.apk"
DEFAULT_WINDOWS_URL = "https://deytt.space/connect/releases/"


def build_update_keyboard(platforms: set[str], apk_url: str, windows_url: str) -> Optional[InlineKeyboardMarkup]:
    """Формирует клавиатуру со ссылками на скачивание только под платформы пользователя."""
    buttons: list[InlineKeyboardButton] = []

    has_android = "android" in platforms
    has_windows = "windows" in platforms

    # Если платформ нет в базе (новый пользователь без устройств) — показываем обе
    if not platforms or (not has_android and not has_windows and not ("ios" in platforms or "macos" in platforms)):
        buttons.append(InlineKeyboardButton(text="скачать apk", url=apk_url))
        buttons.append(InlineKeyboardButton(text="скачать для windows", url=windows_url))
    else:
        if has_android:
            buttons.append(InlineKeyboardButton(text="скачать apk", url=apk_url))
        if has_windows:
            buttons.append(InlineKeyboardButton(text="скачать для windows", url=windows_url))

    if not buttons:
        return None

    # Каждая кнопка на отдельной строке
    return InlineKeyboardMarkup(inline_keyboard=[[btn] for btn in buttons])


async def broadcast_app_update(
    bot,
    version: str,
    apk_url: str = DEFAULT_APK_URL,
    windows_url: str = DEFAULT_WINDOWS_URL,
    status_chat_id: Optional[int] = None,
) -> dict:
    """Выполняет рассылку новости о новой версии connect./<version>."""
    clean_version = version.strip().lstrip("v").removeprefix("connect./")
    text = f"вышло обновление ./connect {clean_version}."

    users = await Database.fetch(
        "SELECT tg_id FROM tg_users WHERE blocked_at IS NULL ORDER BY tg_id"
    )

    sent = 0
    errors = 0
    logger.info("[BROADCAST] Запуск рассылки версии %s для %d пользователей", clean_version, len(users))

    if status_chat_id:
        with contextlib_suppress():
            await bot.send_message(
                status_chat_id,
                f"начата рассылка обновления ./connect {clean_version} ({len(users)} получателей)...",
            )

    for row in users:
        tg_id = row["tg_id"]
        try:
            platforms = await Database.get_user_platforms(tg_id)
            kb = build_update_keyboard(platforms, apk_url, windows_url)

            # Если пользователь сидит только с iOS/Mac, у него не будет кнопок apk/windows
            # Отправляем сообщение только тем, у кого есть хотя бы одна кнопка
            if kb is None:
                continue

            await bot.send_message(tg_id, text, reply_markup=kb)
            sent += 1
            await asyncio.sleep(0.04)  # ~25 сообщений в секунду для лимитов Telegram
        except Exception as exc:
            errors += 1
            logger.debug("[BROADCAST] Ошибка отправки tg_id=%s: %s", tg_id, exc)

    logger.info("[BROADCAST] Рассылка завершена: успешно=%d, ошибок=%d", sent, errors)

    if status_chat_id:
        with contextlib_suppress():
            await bot.send_message(
                status_chat_id,
                f"рассылка ./connect {clean_version} завершена.\nотправлено: {sent}\nошибок: {errors}",
            )

    return {"version": clean_version, "sent": sent, "errors": errors}


class contextlib_suppress:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return True
