# -*- coding: utf-8 -*-
"""Экраны подписки: список тарифов и управление активной подпиской."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import TARIFFS
from database import Database
from keyboards import custom_subscription_kb, tariff_kb
from locales import display_tariff_name, t
from subscription_limits import subscription_device_limit
from tariff_catalog import resolve_effective_device_limit, resolve_subscription_tariff_name
from utils.message_manager import MessageManager

from handlers._subscription import helpers, pricing

router = Router(name="sub_tariffs")


@router.callback_query(F.data == "menu_subscription")
@router.callback_query(F.data == "tariffs_main")
async def show_tariffs(callback: CallbackQuery):
    await callback.answer()
    await helpers.cleanup_pending_invoice(callback.bot, callback.message.chat.id)
    lang = await helpers._language(callback.from_user.id)
    user = await Database.get_user(callback.from_user.id)
    if _active_paid_subscription(user):
        await _show_subscription(callback, user, lang)
        return
    discount_percent = await pricing.active_promo_discount_percent(callback.from_user.id)
    tariffs = await pricing.current_tariffs(callback.from_user.id)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, t(lang, "plans_text"),
        reply_markup=tariff_kb(tariffs, lang, discount_percent), parse_mode="HTML",
        banner_name="subscription",
    )


def _active_paid_subscription(user: dict | None) -> bool:
    if not user or user.get("access_type") != "premium":
        return False
    expires_at = user.get("subscription_expires_at")
    return expires_at is None or expires_at > helpers._utcnow()


def _subscription_device_limit(user: dict) -> int | None:
    return subscription_device_limit(user, TARIFFS)


def _subscription_name(user: dict) -> str:
    return display_tariff_name(resolve_subscription_tariff_name(user, TARIFFS))


async def _show_subscription(callback: CallbackQuery, user: dict, lang: str) -> None:
    expires_at = user.get("subscription_expires_at")
    device_limit = resolve_effective_device_limit(user, TARIFFS)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        t(
            lang, "custom_subscription_text", name=_subscription_name(user),
            devices=device_limit if device_limit is not None else t(lang, "subscription_unlimited"),
            expires_at=expires_at.strftime("%d.%m.%Y") if expires_at else t(lang, "subscription_unlimited"),
        ),
        reply_markup=custom_subscription_kb(
            lang,
            can_change_plan=expires_at is not None and device_limit is not None,
        ),
        parse_mode="HTML", banner_name="subscription",
    )
