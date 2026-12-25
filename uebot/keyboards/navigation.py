# -*- coding: utf-8 -*-
"""Навигационные клавиатуры: назад, повтор, ошибка подключения."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def back_kb(callback_data: str = "back_main", lang: str = "ru") -> InlineKeyboardMarkup:
    """Кнопка назад"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=callback_data)],
    ])


def retry_or_back_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Повторить или назад"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "retry_button"), callback_data="keys_generate")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def error_with_connection_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Ошибка при подключении"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "connection_error_button"), callback_data="menu_ticket")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])
