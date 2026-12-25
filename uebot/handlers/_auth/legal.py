# -*- coding: utf-8 -*-
"""Информационные страницы: меню «инфо», политика, соглашение (callback-цепочка)."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import Database
from keyboards import info_document_kb, info_menu_kb
from locales import t
from utils.message_manager import MessageManager

router = Router(name="auth_legal")


async def _info_lang(callback: CallbackQuery) -> str:
    try:
        user = await Database.get_user(callback.from_user.id)
    except Exception:
        # Information pages remain available during a temporary database outage.
        user = None
    return user.get("lang", "ru") if user else "ru"


@router.callback_query(F.data == "menu_info")
async def menu_info(callback: CallbackQuery):
    await callback.answer()
    lang = await _info_lang(callback)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, t(lang, "info_text"),
        reply_markup=info_menu_kb(lang), parse_mode="HTML", banner_name="info",
    )


@router.callback_query(F.data == "info_privacy")
async def info_privacy(callback: CallbackQuery):
    await callback.answer()
    lang = await _info_lang(callback)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, t(lang, "privacy_policy_text"),
        reply_markup=info_document_kb(lang), parse_mode="HTML", banner_name="privacy",
    )


@router.callback_query(F.data == "info_agreement")
async def info_agreement(callback: CallbackQuery):
    await callback.answer()
    lang = await _info_lang(callback)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, t(lang, "user_agreement_text"),
        reply_markup=info_document_kb(lang), parse_mode="HTML", banner_name="agreement",
    )
