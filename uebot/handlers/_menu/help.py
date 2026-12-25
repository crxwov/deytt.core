# -*- coding: utf-8 -*-
"""Помощь: меню разделов, FAQ и инструкции по протоколам."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from keyboards import back_kb, help_kb
from locales import t
from utils.message_manager import MessageManager

from handlers._menu import common as _common

router = Router(name="menu_help")


@router.callback_query(F.data == "menu_help")
async def show_help(callback: CallbackQuery):
    """Показать меню помощи."""
    await callback.answer()
    lang = await _common._get_user_lang(callback.from_user.id)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        f"{t(lang, 'help_title')}\n\n{t(lang, 'help_choose_topic')}",
        reply_markup=help_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


@router.callback_query(F.data.in_(["help_awg", "help_hysteria", "help_choose", "help_problems", "help_connect"]))
async def show_faq(callback: CallbackQuery):
    """Показать FAQ текст."""
    await callback.answer()
    key = callback.data
    lang = await _common._get_user_lang(callback.from_user.id)
    
    faq_key_map = {
        "help_awg": "faq_awg",
        "help_hysteria": "faq_hysteria",
        "help_choose": "faq_choose",
        "help_problems": "faq_problems",
        "help_connect": "faq_connect",
    }
    
    text = t(lang, faq_key_map.get(key, "error_generic"))
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        text,
        reply_markup=back_kb("menu_help"),
        parse_mode="HTML",
        banner_name="support",
    )


@router.callback_query(F.data.in_(["instruction_hysteria", "instruction_awg"]))
async def show_instruction(callback: CallbackQuery):
    """Показать инструкцию по установке протокола."""
    await callback.answer()
    lang = await _common._get_user_lang(callback.from_user.id)
    
    if callback.data == "instruction_hysteria":
        title = t(lang, "instruction_hysteria_title")
        text = t(lang, "instruction_hysteria_text")
    else:
        title = t(lang, "instruction_awg_title")
        text = t(lang, "instruction_awg_text")
    
    full_text = f"{title}\n\n{text}"
    is_happ = callback.data == "instruction_hysteria"
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        full_text,
        reply_markup=back_kb("keys_manage_hysteria" if is_happ else "back_keys"),
        parse_mode="HTML",
        banner_name="happ" if is_happ else "amneziawg",
    )
