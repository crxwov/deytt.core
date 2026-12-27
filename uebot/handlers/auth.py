# ruff: noqa: F401
# -*- coding: utf-8 -*-
"""Фасад «Вход пользователя в новый flow бота».

Собирает роутер из тематических модулей ``handlers._auth`` и реэкспортирует
их имена, поэтому ``from handlers.auth import cmd_start`` и патчи
``auth.<имя>`` остаются валидными.
"""

import logging

from aiogram import Router

from database import Database
from handlers._auth.forget_me import forget_me, forget_me_cancel, forget_me_confirm
from handlers._auth.forget_me import router as _forget_me_router
from handlers._auth.legal import (
    _info_lang,
    info_agreement,
    info_document_kb,
    info_menu_kb,
    info_privacy,
    menu_info,
)
from handlers._auth.legal import router as _legal_router
from handlers._auth.onboarding import _finish_onboarding, onboarding_check, onboarding_skip
from handlers._auth.onboarding import router as _onboarding_router
from handlers._auth.payment_support import payment_support
from handlers._auth.payment_support import router as _payment_support_router
from handlers._auth.start import (
    REFERRAL_PREFIX,
    REFERRAL_REWARD_DAYS,
    _parse_referrer_tg_id,
    _parse_source_tag,
    _send_referral_reward_notifications,
    cmd_start,
)
from handlers._auth.start import router as _start_router
from handlers.menu import show_main_menu
from utils.message_manager import MessageManager

router = Router(name="auth")
router.include_router(_start_router)
router.include_router(_onboarding_router)
router.include_router(_forget_me_router)
router.include_router(_payment_support_router)
router.include_router(_legal_router)

logger = logging.getLogger(__name__)
