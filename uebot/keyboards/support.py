# -*- coding: utf-8 -*-
"""Клавиатуры техподдержки (Сценарий Б: живой чат)."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def support_confirm_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Подтверждение обращения в техподдержку"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "support_yes"), callback_data="support_yes")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def support_waiting_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Окно ожидания техподдержки — с кнопкой закрытия тикета"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "ticket_close"), callback_data="ticket_close")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])
