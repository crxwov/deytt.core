# -*- coding: utf-8 -*-
"""Логика подписки, разбитая по сценариям.

``helpers`` — общие помощники (время, язык, очистка invoice); ``pricing`` —
расчёт тарифов, апгрейдов и докупок; ``tariffs`` — экраны подписки;
``referral`` — реферальная ссылка; ``promo`` — промокоды; ``custom_plan`` —
конструктор; ``buy`` — выбор способа оплаты; ``stars`` и ``platega`` —
платёжные потоки.
"""

from .buy import choose_payment_method
from .custom_plan import (
    adjust_custom_plan,
    adjust_custom_proxy_only,
    adjust_custom_upgrade_devices,
    adjust_custom_upgrade_months,
    change_custom_plan,
    choose_custom_plan,
    close_custom_command,
    confirm_custom_proxy_only,
    confirm_custom_upgrade,
    custom_noop,
    show_custom_command,
    start_custom_plan,
    start_custom_proxy_only,
)
from .helpers import (
    PAYLOAD_PREFIX,
    _ensure_promo_user,
    _format_referral_link,
    _language,
    _tariff_banner,
    _utcnow,
    cleanup_pending_invoice,
)
from .platega import (
    _cancel_platega_expiry,
    _platega_notification_sent,
    create_platega_payment,
    handle_platega_callback,
)
from .pricing import (
    _custom_tariff,
    _device_addon_tariff,
    _record_purchase,
    _stars_payment_matches,
    _subscription_code,
    _tariff,
    _time_addon_tariff,
    _upgrade_tariff,
)
from .promo import _show_promo_prompt, redeem_promo, show_promo_command, show_promo_prompt
from .referral import show_referral
from .stars import accept_successful_payment, approve_checkout, create_invoice
from .tariffs import (
    _active_paid_subscription,
    _show_subscription,
    _subscription_device_limit,
    _subscription_name,
    show_tariffs,
)

__all__ = [
    "PAYLOAD_PREFIX",
    "_active_paid_subscription",
    "_cancel_platega_expiry",
    "_custom_tariff",
    "_device_addon_tariff",
    "_ensure_promo_user",
    "_format_referral_link",
    "_language",
    "_platega_notification_sent",
    "_record_purchase",
    "_show_promo_prompt",
    "_show_subscription",
    "_stars_payment_matches",
    "_subscription_code",
    "_subscription_device_limit",
    "_subscription_name",
    "_tariff",
    "_tariff_banner",
    "_time_addon_tariff",
    "_upgrade_tariff",
    "_utcnow",
    "accept_successful_payment",
    "adjust_custom_plan",
    "adjust_custom_proxy_only",
    "adjust_custom_upgrade_devices",
    "adjust_custom_upgrade_months",
    "approve_checkout",
    "change_custom_plan",
    "choose_custom_plan",
    "choose_payment_method",
    "cleanup_pending_invoice",
    "close_custom_command",
    "confirm_custom_proxy_only",
    "confirm_custom_upgrade",
    "custom_noop",
    "create_invoice",
    "create_platega_payment",
    "handle_platega_callback",
    "redeem_promo",
    "show_custom_command",
    "show_promo_command",
    "show_promo_prompt",
    "show_referral",
    "show_tariffs",
    "start_custom_plan",
    "start_custom_proxy_only",
]
