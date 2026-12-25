# -*- coding: utf-8 -*-
"""Клавиатура помощи."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def help_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Меню помощи"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "help_how_to_connect"), callback_data="help_connect")],
        [InlineKeyboardButton(text=t(lang, "help_what_is_awg"), callback_data="help_awg")],
        [InlineKeyboardButton(text=t(lang, "help_what_is_hysteria"), callback_data="help_hysteria")],
        [InlineKeyboardButton(text=t(lang, "help_how_to_choose"), callback_data="help_choose")],
        [InlineKeyboardButton(text=t(lang, "help_common_problems"), callback_data="help_problems")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])
