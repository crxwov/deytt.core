# -*- coding: utf-8 -*-
"""Клавиатуры настроек: язык и тема оформления."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def language_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Выбор языка"""
    from locales import t
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇷🇺 русский", callback_data="lang_ru")],
        [InlineKeyboardButton(text="🇬🇧 english", callback_data="lang_en")],
        [InlineKeyboardButton(text="🇺🇦 українська", callback_data="lang_uk")],
        [InlineKeyboardButton(text="🇰🇿 қазақша", callback_data="lang_kk")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def settings_kb(lang: str = "ru", user_email: str | None = None) -> InlineKeyboardMarkup:
    """Настройки пользовательского оформления, языка и привязки Gmail."""
    gmail_label = f"📧 {user_email}" if user_email else t(lang, "btn_link_gmail")
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=gmail_label, callback_data="settings_gmail")],
        [InlineKeyboardButton(text=t(lang, "btn_choose_theme"), callback_data="settings_theme")],
        [InlineKeyboardButton(text=t(lang, "btn_language"), callback_data="menu_language")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def gmail_manage_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Управление привязанной почтой Gmail."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ изменить gmail", callback_data="settings_gmail_change")],
        [InlineKeyboardButton(text="🗑 отвязать почту", callback_data="settings_gmail_unlink")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="menu_settings")],
    ])


def gmail_cancel_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Отмена ввода почты или кода."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="← отмена", callback_data="menu_settings")],
    ])


def gmail_code_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Клавиатура шага ввода кода."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 отправить код повторно", callback_data="settings_gmail_resend")],
        [InlineKeyboardButton(text="← отмена", callback_data="menu_settings")],
    ])


def gmail_unlink_confirm_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Подтверждение отвязки почты."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ да, отвязать", callback_data="settings_gmail_unlink_confirm")],
        [InlineKeyboardButton(text="← отмена", callback_data="settings_gmail")],
    ])


def theme_kb(lang: str = "ru", current_theme: str = "theme3") -> InlineKeyboardMarkup:
    """Выбор одной из трёх тем оформления."""
    labels = {
        "theme1": t(lang, "theme_1"),
        "theme2": t(lang, "theme_2"),
        "theme3": t(lang, "theme_3"),
    }
    rows = []
    for theme in ("theme1", "theme2", "theme3"):
        marker = "✓ " if theme == current_theme else ""
        rows.append([
            InlineKeyboardButton(
                text=f"{marker}{labels[theme]}",
                callback_data=f"theme_select_{theme}",
            )
        ])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="menu_settings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
