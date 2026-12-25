# -*- coding: utf-8 -*-
"""Выбор и смена языка интерфейса."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import Database
from keyboards import language_kb
from locales import t
from utils.message_manager import MessageManager

from handlers._menu import common as _common

router = Router(name="menu_language")


@router.callback_query(F.data == "menu_language")
async def show_language_select(callback: CallbackQuery):
    """Показать выбор языка."""
    await callback.answer()
    lang = await _common._get_user_lang(callback.from_user.id)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        t(lang, "language_title"),
        reply_markup=language_kb(lang),
        parse_mode="HTML",
        banner_name="settings",
    )


SUPPORTED_LANGS = {"ru", "en"}


@router.callback_query(F.data.startswith("lang_"))
async def change_language(callback: CallbackQuery):
    """Смена языка пользователя."""
    await callback.answer()
    lang = callback.data.replace("lang_", "")
    if lang not in SUPPORTED_LANGS:
        return
    tg_id = callback.from_user.id
    
    await Database.update_language(tg_id, lang)
    await Database.log_action(tg_id, "language_changed", lang)
    
    # Мгновенно показываем главное меню на новом языке
    await _common._show_main_menu(callback)
