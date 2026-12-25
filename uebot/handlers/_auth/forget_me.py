# -*- coding: utf-8 -*-
"""Самоудаление профиля по команде /forget_me с подтверждением."""

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from database import Database
from locales import t
from utils import admin_client
from utils.key_operations import OwnerKeysBusy, owner_key_operation

logger = logging.getLogger(__name__)
router = Router(name="auth_forget_me")


def _is_user_blocked(user: dict | None) -> bool:
    return bool(user and user.get("blocked_at") is not None)


@router.message(Command("forget_me"))
async def forget_me(message: Message):
    """Сбросить собственный профиль после подтверждения."""
    try:
        user = await Database.get_user(message.from_user.id)
    except Exception:
        user = None
    lang = user.get("lang", "ru") if user else "ru"
    try:
        blocked = _is_user_blocked(user) or await Database.is_blocked(message.from_user.id)
    except Exception:
        blocked = _is_user_blocked(user)
    if blocked:
        await message.answer(t(lang, "auth_blocked"))
        return
    await message.answer(
        t(lang, "forget_me_text"),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=t(lang, "forget_me_confirm"), callback_data="forget_me_confirm")],
            [InlineKeyboardButton(text=t(lang, "cancel"), callback_data="forget_me_cancel")],
        ]),
    )


@router.callback_query(F.data == "forget_me_cancel")
async def forget_me_cancel(callback: CallbackQuery):
    try:
        user = await Database.get_user(callback.from_user.id)
    except Exception:
        user = None
    lang = user.get("lang", "ru") if user else "ru"
    await callback.answer(t(lang, "cancelled"))
    try:
        await callback.message.delete()
    except Exception:
        pass


@router.callback_query(F.data == "forget_me_confirm")
async def forget_me_confirm(callback: CallbackQuery, state: FSMContext):
    from handlers.keys import _remove_all_user_awg_peers, _sync_xray_clients

    tg_id = callback.from_user.id
    try:
        user = await Database.get_user(tg_id)
    except Exception:
        user = None
    lang = user.get("lang", "ru") if user else "ru"
    try:
        blocked = _is_user_blocked(user) or await Database.is_blocked(tg_id)
    except Exception:
        blocked = _is_user_blocked(user)
    if blocked:
        await callback.answer(t(lang, "auth_blocked"), show_alert=True)
        return
    try:
        async with owner_key_operation(tg_id):
            # A key operation may have changed the account while confirmation
            # waited. Deletion and provisioning must inspect the same owner
            # only after acquiring their shared lock.
            try:
                current_user = await Database.get_user(tg_id)
                blocked = _is_user_blocked(current_user) or await Database.is_blocked(tg_id)
            except Exception as error:
                logger.warning("[FORGET_ME] Account recheck failed: %s", type(error).__name__)
                await callback.answer(t(lang, "error_generic"), show_alert=True)
                return
            lang = (current_user or {}).get("lang", lang)
            if blocked:
                await callback.answer(t(lang, "auth_blocked"), show_alert=True)
                return
            if current_user is not None:
                try:
                    await admin_client.revoke_user_plans(tg_id, reason="forget_me")
                except Exception as exc:
                    logger.warning("[FORGET_ME] Failed to revoke user plans for tg_id=%s: %s", tg_id, exc)
                await _remove_all_user_awg_peers(tg_id)
                await Database.forget_user_profile(tg_id)
                try:
                    await _sync_xray_clients()
                except Exception as exc:
                    logger.warning("[FORGET_ME] Failed to sync Xray after forget_me for tg_id=%s: %s", tg_id, exc)
    except OwnerKeysBusy:
        await callback.answer(t(lang, "error_generic"), show_alert=True)
        return
    await state.clear()
    await callback.answer(t(lang, "profile_deleted"), show_alert=True)
    try:
        await callback.message.delete()
    except Exception:
        pass
    await callback.bot.send_message(callback.message.chat.id, t(lang, "profile_deleted_restart"))

