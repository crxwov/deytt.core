# -*- coding: utf-8 -*-
"""Клавиатура подтверждения сброса ключей."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def reset_keys_confirm_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Подтверждение сброса ключей"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "keys_reset_yes"), callback_data="keys_reset")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_keys")],
    ])
