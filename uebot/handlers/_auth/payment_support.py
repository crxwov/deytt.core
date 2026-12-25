# -*- coding: utf-8 -*-
"""Команда /paysupport: стабильный канал поддержки для платёжного флоу."""

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from database import Database
from keyboards import payment_support_kb
from locales import t

router = Router(name="auth_payment_support")


@router.message(Command("paysupport"))
async def payment_support(message: Message):
    """Give payers a stable support route required by Telegram's payment flow."""
    user = await Database.get_user(message.from_user.id)
    lang = user.get("lang", "ru") if user else "ru"
    await message.answer(
        t(lang, "payment_support_text"),
        reply_markup=payment_support_kb(lang),
        parse_mode="HTML",
    )
