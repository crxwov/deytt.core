# -*- coding: utf-8 -*-
"""Клавиатуры информационных страниц (легальный раздел)."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def info_menu_kb(lang: str = "ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_privacy"), callback_data="info_privacy")],
        [InlineKeyboardButton(text=t(lang, "btn_agreement"), callback_data="info_agreement")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def info_document_kb(lang: str = "ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_back_to_info"), callback_data="menu_info")],
    ])
