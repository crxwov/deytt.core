# -*- coding: utf-8 -*-
"""Клавиатуры онбординга и обязательного канала."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def onboarding_kb(channel_url: str, lang: str = "ru") -> InlineKeyboardMarkup:
    buttons = []
    if channel_url:
        buttons.append([InlineKeyboardButton(text=t(lang, "onboarding_open_channel"), url=channel_url)])
    buttons.extend([
        [InlineKeyboardButton(text=t(lang, "onboarding_confirm"), callback_data="onboarding_check")],
        [InlineKeyboardButton(text=t(lang, "onboarding_skip"), callback_data="onboarding_skip")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def required_channel_kb(channel_url: str, lang: str = "ru") -> InlineKeyboardMarkup:
    """Обязательная подписка без кнопки обхода."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "required_channel_open"), url=channel_url)],
        [InlineKeyboardButton(
            text=t(lang, "required_channel_check"),
            callback_data="required_channel_check",
        )],
    ])
