# ruff: noqa: F401
# -*- coding: utf-8 -*-
"""Фасад «Главное меню и помощь».

Собирает роутер из тематических модулей ``handlers._menu`` и реэкспортирует
их публичные имена, поэтому ``from handlers.menu import show_main_menu`` и
``menu.<обработчик>`` остаются валидными.
"""

import logging

from aiogram import Router

from database import Database
from handlers._menu import common as _common
from handlers._menu import help as _help
from handlers._menu import language as _language
from handlers._menu import settings as _settings
from handlers._menu import tickets as _tickets
from handlers._menu import traffic as _traffic
from handlers._menu.common import (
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
from handlers._menu.help import show_faq, show_help, show_instruction
from handlers._menu.language import change_language, show_language_select
from handlers._menu.settings import _render_theme_select, change_theme, show_settings, show_theme_select
from handlers._menu.tickets import menu_support_redirect, menu_ticket_redirect, open_active_ticket
from handlers._menu.traffic import show_traffic
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)

# Порядок включения совпадает с исходным порядком обработчиков в модуле;
# все фильтры не пересекаются, поэтому диспетчеризация не меняется.
router = Router(name="menu")
router.include_router(_common.router)
router.include_router(_help.router)
router.include_router(_settings.router)
router.include_router(_language.router)
router.include_router(_tickets.router)
router.include_router(_traffic.router)
