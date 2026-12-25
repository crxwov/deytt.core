# -*- coding: utf-8 -*-
"""Реферальная программа: персональная ссылка и счётчик приглашённых."""

from aiogram import F, Router
from aiogram.types import CallbackQuery
from aiogram.utils.deep_linking import create_start_link

from database import Database
from keyboards import back_kb
from locales import t
from utils.message_manager import MessageManager

from handlers._subscription import helpers

router = Router(name="sub_referral")


@router.callback_query(F.data == "menu_referral")
async def show_referral(callback: CallbackQuery):
    await callback.answer()
    lang = await helpers._language(callback.from_user.id)
    link = await create_start_link(
        callback.bot, f"ref_{callback.from_user.id}", encode=False
    )
    invited_count = await Database.count_referrals(callback.from_user.id)
    # HTML <pre><code class="language-promo"> gives Telegram's copyable code
    # block and keeps the referral URL from being rendered as a long preview.
    formatted_link = helpers._format_referral_link(link)
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        t(lang, "referral_text", link=formatted_link, count=invited_count),
        reply_markup=back_kb("back_main"),
        parse_mode="HTML",
        banner_name="referral",
    )
