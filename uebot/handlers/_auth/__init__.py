# -*- coding: utf-8 -*-
"""Логика входа пользователя, разбитая по сценариям.

``start`` — /start и рефералы; ``onboarding`` — закрытие устаревшего
онбординга; ``forget_me`` — самоудаление профиля; ``payment_support`` —
команда /paysupport; ``legal`` — информационные страницы.
"""

from .forget_me import forget_me, forget_me_cancel, forget_me_confirm
from .legal import _info_lang, info_document_kb, info_menu_kb, info_agreement, info_privacy, menu_info
from .onboarding import _finish_onboarding, onboarding_check, onboarding_skip
from .payment_support import payment_support
from .start import (
    REFERRAL_PREFIX,
    REFERRAL_REWARD_DAYS,
    _parse_referrer_tg_id,
    _parse_source_tag,
    _send_referral_reward_notifications,
    cmd_start,
)

__all__ = [
    "REFERRAL_PREFIX",
    "REFERRAL_REWARD_DAYS",
    "_finish_onboarding",
    "_info_lang",
    "_parse_referrer_tg_id",
    "_parse_source_tag",
    "_send_referral_reward_notifications",
    "cmd_start",
    "forget_me",
    "forget_me_cancel",
    "forget_me_confirm",
    "info_agreement",
    "info_document_kb",
    "info_menu_kb",
    "info_privacy",
    "menu_info",
    "onboarding_check",
    "onboarding_skip",
    "payment_support",
]
