# -*- coding: utf-8 -*-
"""Промокоды: экран ввода, команда /promo и погашение кода."""

import re

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards import back_kb
from locales import t
from states import PromoStates
from utils.message_manager import MessageManager

from handlers._subscription import grants, helpers

router = Router(name="sub_promo")

# shortcut: hardcoded per-promo message; move to a promo_codes column if more promos need custom notifications
PROMO_ACTIVATION_NOTIFICATIONS = {
    "samplepromo2026": "promo activated",
}


async def _show_promo_prompt(bot, chat_id: int, tg_id: int, state: FSMContext) -> None:
    lang = await helpers._language(tg_id)
    await state.set_state(PromoStates.waiting_for_code)
    await MessageManager.send_or_edit(
        bot, chat_id, t(lang, "promo_prompt"),
        reply_markup=back_kb("back_main"), parse_mode="HTML",
        banner_name="promo",
    )


@router.callback_query(F.data == "menu_promo")
async def show_promo_prompt(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await _show_promo_prompt(
        callback.bot, callback.message.chat.id, callback.from_user.id, state,
    )


@router.message(Command("promo"))
async def show_promo_command(message: Message, state: FSMContext):
    """Open the promo flow instead of treating `/promo` as a promo code."""
    await helpers._ensure_promo_user(message)
    await _show_promo_prompt(message.bot, message.chat.id, message.from_user.id, state)


@router.message(PromoStates.waiting_for_code)
async def redeem_promo(message: Message, state: FSMContext):
    await helpers._ensure_promo_user(message)
    lang = await helpers._language(message.from_user.id)
    promo_code = message.text or ""
    # Command filters normally claim this update first. Keep this guard here
    # too: an already-active FSM state must never redeem `/promo` as a code.
    if re.fullmatch(r"/promo(?:@[A-Za-z0-9_]+)?", promo_code.strip(), re.IGNORECASE):
        await _show_promo_prompt(message.bot, message.chat.id, message.from_user.id, state)
        return
    try:
        await message.delete()
    except Exception:
        pass
    redeemed, result_key, grant_months = await Database.redeem_promo_code(
        message.from_user.id,
        promo_code,
    )
    await state.clear()
    await MessageManager.send_or_edit(
        message.bot,
        message.chat.id,
        t(lang, result_key),
        reply_markup=back_kb("back_main"),
        parse_mode="HTML",
        banner_name="promo",
    )
    if redeemed:
        notification_text = PROMO_ACTIVATION_NOTIFICATIONS.get(promo_code.strip().lower())
        if notification_text:
            await helpers.send_payment_message(message.bot, message.chat.id, notification_text)
    if result_key.startswith("promo_applied_") and grant_months:
        # промо-активация сама по себе даёт прокси: план на дефолтную квоту
        # панели, срок — наградной период (повтор продлевает и копит квоту)
        await grants.issue_promo_plans(
            message.bot, message.chat.id, message.from_user.id, lang, grant_months,
        )
    elif result_key == "promo_applied_trial_discount":
        await grants.issue_promo_plans(
            message.bot, message.chat.id, message.from_user.id, lang,
            months=0, days=14, unlimited_traffic=True,
        )
