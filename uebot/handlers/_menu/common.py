# -*- coding: utf-8 -*-
"""Главное меню: рендер, вспомогательные выборки и навигация в меню."""

import logging
from datetime import UTC, datetime

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import TARIFFS
from database import Database
from keyboards import main_menu_kb
from locales import display_tariff_name, t
from tariff_catalog import resolve_subscription_tariff_name
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)

VALID_THEMES = frozenset({"theme1", "theme2", "theme3"})

router = Router(name="menu_main")


def _utcnow() -> datetime:
    """Return naive UTC to match the existing PostgreSQL TIMESTAMP columns."""
    return datetime.now(UTC).replace(tzinfo=None)


async def _get_user_lang(tg_id: int) -> str:
    """Получает язык пользователя из БД."""
    user = await Database.get_user(tg_id)
    return user.get("lang", "ru") if user else "ru"


async def _get_user_theme(tg_id: int) -> str:
    """Получает тему пользователя и безопасно откатывает неизвестные значения."""
    user = await Database.get_user(tg_id)
    theme = user.get("ui_theme", "theme3") if user else "theme3"
    return theme if theme in VALID_THEMES else "theme3"


async def show_main_menu(bot, chat_id: int, tg_id: int, username: str = "user"):
    """Универсальная функция показа главного меню.
    
    Может вызываться как из CallbackQuery, так и из Message handler.
    Использует локализацию через t().
    
    Args:
        bot: Bot instance
        chat_id: Chat ID для отправки сообщения
        tg_id: Telegram ID пользователя (для получения языка и тикетов)
        username: Username для приветствия
    """
    lang = await _get_user_lang(tg_id)
    
    user = await Database.get_user(tg_id)
    expires_at = user.get("subscription_expires_at") if user else None
    tariff_code = user.get("subscription_tariff_code") if user else None
    if user and user.get("access_type") == "premium" and not tariff_code and Database._pool is not None:
        payment = await Database.fetchrow(
            "SELECT tariff_code FROM payments WHERE tg_id=$1 ORDER BY id DESC LIMIT 1",
            tg_id,
        )
        tariff_code = payment["tariff_code"] if payment else None
    if user and user.get("access_type") == "premium":
        tariff_name = display_tariff_name(resolve_subscription_tariff_name(
            {**user, "subscription_tariff_code": tariff_code}, TARIFFS,
        ))
    else:
        tariff_name = display_tariff_name(
            "deytt./trial" if user and user.get("access_type") == "trial"
            else "deytt./custom"
        )
    has_subscription = False
    if user and user.get("access_type") == "trial" and expires_at and expires_at > _utcnow():
        has_subscription = True
        subscription = t(
            lang, "subscription_active", tariff=tariff_name,
            expires_at=expires_at.strftime("%d.%m.%Y"),
        )
    elif user and user.get("access_type") == "premium" and (
        expires_at is None or expires_at > _utcnow()
    ):
        has_subscription = True
        if expires_at:
            subscription = t(
                lang, "subscription_active", tariff=tariff_name,
                expires_at=expires_at.strftime("%d.%m.%Y"),
            )
        else:
            subscription = t(lang, "subscription_active_short", tariff=tariff_name)
    else:
        subscription = t(lang, "subscription_inactive")
    text = f"{t(lang, 'main_menu_greeting', username=username)}\n{subscription}"
    
    # Every active paid plan has the same management entry point: the user can
    # see the exact expiry/device limit and choose extension or extra devices.
    has_custom_subscription = bool(
        has_subscription and user and user.get("access_type") == "premium"
    )
    kb = main_menu_kb(
        lang, has_subscription=has_subscription,
        has_custom_subscription=has_custom_subscription,
    )
    
    await MessageManager.send_or_edit(
        bot, chat_id, text, reply_markup=kb, parse_mode="HTML", banner_name="menu"
    )


async def _show_main_menu(callback: CallbackQuery):
    """Показывает главное меню на языке пользователя с кнопкой активного тикета.
    
    Обёртка над show_main_menu для использования с CallbackQuery.
    """
    tg_id = callback.from_user.id
    username = callback.from_user.username or "user"
    await show_main_menu(callback.bot, callback.message.chat.id, tg_id, username)


@router.callback_query(F.data == "required_channel_check")
async def required_channel_check(callback: CallbackQuery):
    """После успешной проверки подписки открыть главное меню."""
    await callback.answer()
    tg_id = callback.from_user.id
    username = callback.from_user.username or "user"
    from handlers._auth.start import _finish_start_onboarding
    await _finish_start_onboarding(callback.bot, callback.message.chat.id, tg_id, username)


@router.callback_query(F.data == "back_main")
async def back_to_main(callback: CallbackQuery):
    """Возврат в главное меню из любого раздела."""
    await callback.answer()
    try:
        from handlers.subscription import cleanup_pending_invoice
        await cleanup_pending_invoice(callback.bot, callback.message.chat.id)
    except Exception:
        logger.exception("Не удалось удалить ожидающий invoice")
    await _show_main_menu(callback)


@router.callback_query(F.data == "back_help")
async def back_to_help(callback: CallbackQuery):
    """Совместимость со старыми сообщениями: возврат в главное меню."""
    await callback.answer()
    await _show_main_menu(callback)
