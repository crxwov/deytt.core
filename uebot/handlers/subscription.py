# ruff: noqa: F401
# -*- coding: utf-8 -*-
"""Фасад «Тарифы и приём оплаты».

Собирает роутер из тематических модулей ``handlers._subscription`` в исходном
порядке регистрации фильтров и реэкспортирует их имена, поэтому
``from handlers.subscription import handle_platega_callback, router`` и
``subscription.<имя>`` остаются валидными.
"""

import asyncio
import logging

from aiogram import Router

from config import CUSTOM_TARIFFS_BY_DEVICES, TARIFFS
from database import Database
from handlers._subscription import buy as _buy
from handlers._subscription import custom_plan as _custom_plan
from handlers._subscription import helpers as _helpers
from handlers._subscription import platega as _platega
from handlers._subscription import pricing as _pricing
from handlers._subscription import promo as _promo
from handlers._subscription import referral as _referral
from handlers._subscription import stars as _stars
from handlers._subscription import tariffs as _tariffs
from handlers._subscription.buy import (
    choose_payment_method, pick_awg_addon, pick_proxy_addon,
    render_payment_screen,
)
from handlers._subscription.custom_plan import (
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
from handlers._subscription.helpers import (
    PAYLOAD_PREFIX,
    _ensure_promo_user,
    _format_referral_link,
    _language,
    _pending_invoices,
    _tariff_banner,
    _utcnow,
    cleanup_pending_invoice,
)
from handlers._subscription.platega import (
    _cancel_platega_expiry,
    _platega_expiry_tasks,
    _platega_notification_sent,
    _notify_platega_expired,
    create_platega_payment,
    handle_platega_callback,
)
from handlers._subscription.platega import (
    PlategaError,
    create_payment,
    get_payment_status,
    get_transaction,
    parse_payload,
)
from handlers._subscription.pricing import (
    _custom_tariff,
    _device_addon_tariff,
    _record_purchase,
    _stars_payment_matches,
    _subscription_code,
    _tariff,
    _time_addon_tariff,
    _upgrade_tariff,
)
from handlers._subscription.promo import (
    _show_promo_prompt,
    redeem_promo,
    show_promo_command,
    show_promo_prompt,
)
from handlers._subscription.referral import create_start_link, show_referral
from handlers._subscription.stars import (
    accept_successful_payment,
    approve_checkout,
    create_invoice,
)
from handlers._subscription.tariffs import (
    _active_paid_subscription,
    _show_subscription,
    _subscription_device_limit,
    _subscription_name,
    show_tariffs,
)
from locales import display_tariff_name, t
from states import PromoStates, SubscriptionStates
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)

# Порядок включения повторяет исходную последовательность декораторов:
# buy_manual (custom_plan) регистрируется раньше buy_ (buy), поэтому
# диспетчеризация aiogram не меняется.
router = Router(name="subscription")
router.include_router(_referral.router)
router.include_router(_tariffs.router)
router.include_router(_promo.router)
router.include_router(_custom_plan.router)
router.include_router(_buy.router)
router.include_router(_platega.router)
router.include_router(_stars.router)
