# -*- coding: utf-8 -*-
"""Логика разделов главного меню, разбитая по темам.

``common`` — рендер главного меню и навигация; ``help`` — помощь/FAQ/инструкции;
``settings`` — темы оформления; ``language`` — смена языка; ``tickets`` —
активный тикет и редиректы в поддержку. Общие помощники вызываются через
модуль ``common`` (позднее связывание), чтобы monkeypatch в тестах работал
из одной точки.
"""

from .common import (
    VALID_THEMES,
    _get_user_lang,
    _get_user_theme,
    _show_main_menu,
    _utcnow,
    back_to_help,
    back_to_main,
    required_channel_check,
    show_main_menu,
)
from .help import show_faq, show_help, show_instruction
from .language import change_language, show_language_select
from .settings import _render_theme_select, change_theme, show_settings, show_theme_select
from .tickets import menu_support_redirect, menu_ticket_redirect, open_active_ticket
from .traffic import show_traffic

__all__ = [
    "VALID_THEMES",
    "_get_user_lang",
    "_get_user_theme",
    "_render_theme_select",
    "_show_main_menu",
    "_utcnow",
    "back_to_help",
    "back_to_main",
    "change_language",
    "change_theme",
    "menu_support_redirect",
    "menu_ticket_redirect",
    "open_active_ticket",
    "required_channel_check",
    "show_faq",
    "show_help",
    "show_instruction",
    "show_language_select",
    "show_main_menu",
    "show_settings",
    "show_traffic",
    "show_theme_select",
]
