# -*- coding: utf-8 -*-
"""Устаревший онбординг: подтверждение и пропуск закрывают его без доступа."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import Database
from handlers.menu import show_main_menu

router = Router(name="auth_onboarding")


async def _finish_onboarding(callback: CallbackQuery) -> None:
    """Закрывает устаревший onboarding без выдачи бесплатного доступа."""
    tg_id = callback.from_user.id
    username = callback.from_user.username or "user"
    await Database.mark_onboarding_completed(tg_id)
    await Database.log_action(tg_id, "onboarding_completed")
    await show_main_menu(callback.bot, callback.message.chat.id, tg_id, username)


@router.callback_query(F.data == "onboarding_check")
async def onboarding_check(callback: CallbackQuery):
    await callback.answer()
    await _finish_onboarding(callback)


@router.callback_query(F.data == "onboarding_skip")
async def onboarding_skip(callback: CallbackQuery):
    await callback.answer()
    await _finish_onboarding(callback)
