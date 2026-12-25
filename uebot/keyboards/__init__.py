# -*- coding: utf-8 -*-
"""Инлайн-клавиатуры для Telegram-бота (все тексты со строчной буквы, эмодзи по системе).

Каждая тема — отдельный маленький файл; модуль-пакет реэкспортирует все
клавиатуры, чтобы старые импорты ``from keyboards import <имя>`` работали без
изменений.
"""

from .custom_plan import (
    custom_plan_kb,
    custom_proxy_only_kb,
    custom_subscription_kb,
    custom_upgrade_kb,
)
from .help import help_kb
from .info import info_document_kb, info_menu_kb
from .keys import (
    device_icon,
    format_device_model_label,
    happ_device_detail_kb,
    happ_devices_kb,
    keys_created_kb,
    keys_empty_kb,
    keys_manage_awg_kb,
    keys_manage_awg31_kb,
    keys_manage_connect_kb,
    keys_manage_hysteria_kb,
    keys_proxy_kb,
)
from .main_menu import main_menu_kb
from .navigation import back_kb, error_with_connection_kb, retry_or_back_kb
from .onboarding import onboarding_kb, required_channel_kb
from .payment import (
    payment_method_kb,
    payment_success_kb,
    payment_support_kb,
    platega_payment_kb,
)
from .reset import reset_keys_confirm_kb
from .settings import (
    gmail_cancel_kb,
    gmail_code_kb,
    gmail_manage_kb,
    gmail_unlink_confirm_kb,
    language_kb,
    settings_kb,
    theme_kb,
)
from .support import support_confirm_kb, support_waiting_kb
from .survey import (
    survey_confirm_kb,
    survey_obfs_type_kb,
    survey_protocol_choice_kb,
    survey_server_choice_kb,
    survey_yes_no_kb,
)
from .tariff import tariff_kb
from .ticket import (
    close_ticket_kb,
    new_ticket_after_close_kb,
    ticket_category_kb,
    ticket_preview_kb,
    ticket_protocol_kb,
    ticket_sent_kb,
)

__all__ = [
    "device_icon",
    "format_device_model_label",
    "happ_device_detail_kb",
    "happ_devices_kb",
    "back_kb",
    "close_ticket_kb",
    "custom_plan_kb",
    "custom_proxy_only_kb",
    "custom_subscription_kb",
    "custom_upgrade_kb",
    "error_with_connection_kb",
    "gmail_cancel_kb",
    "gmail_code_kb",
    "gmail_manage_kb",
    "gmail_unlink_confirm_kb",
    "help_kb",
    "info_document_kb",
    "info_menu_kb",
    "keys_created_kb",
    "keys_empty_kb",
    "keys_manage_awg_kb",
    "keys_manage_awg31_kb",
    "keys_manage_connect_kb",
    "keys_manage_hysteria_kb",
    "keys_proxy_kb",
    "language_kb",
    "main_menu_kb",
    "new_ticket_after_close_kb",
    "onboarding_kb",
    "payment_method_kb",
    "payment_success_kb",
    "payment_support_kb",
    "platega_payment_kb",
    "required_channel_kb",
    "reset_keys_confirm_kb",
    "retry_or_back_kb",
    "settings_kb",
    "support_confirm_kb",
    "support_waiting_kb",
    "survey_confirm_kb",
    "survey_obfs_type_kb",
    "survey_protocol_choice_kb",
    "survey_server_choice_kb",
    "survey_yes_no_kb",
    "tariff_kb",
    "theme_kb",
    "ticket_category_kb",
    "ticket_preview_kb",
    "ticket_protocol_kb",
    "ticket_sent_kb",
]
