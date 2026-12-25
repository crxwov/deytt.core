# -*- coding: utf-8 -*-
"""Клавиатуры конструктора индивидуальной подписки (устройства, время, итог)."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def custom_subscription_kb(
    lang: str = "ru", *, can_change_plan: bool = True,
) -> InlineKeyboardMarkup:
    rows = []
    if can_change_plan:
        rows.append([InlineKeyboardButton(
            text=t(lang, "custom_change_plan"), callback_data="custom_change_plan",
        )])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def custom_upgrade_kb(
    extra_devices: int, target_devices: int, months: int, lang: str = "ru",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="−", callback_data="custom_upgrade_devices_adjust_-1"),
            InlineKeyboardButton(text=f"📱 +{extra_devices} устр.", callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_upgrade_devices_adjust_1"),
        ],
        [
            InlineKeyboardButton(text="−", callback_data="custom_upgrade_months_adjust_-1"),
            InlineKeyboardButton(text=f"🕒 +{months} мес.", callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_upgrade_months_adjust_1"),
        ],
        [InlineKeyboardButton(text=t(lang, "custom_confirm"), callback_data="custom_upgrade_confirm")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="menu_subscription")],
    ])


def custom_proxy_only_kb(gb: int, months: int, lang: str = "ru") -> InlineKeyboardMarkup:
    """Конструктор урезанного тарифа: только прокси, без устройств."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="−", callback_data="custom_proxy_adjust_gb_-1"),
            InlineKeyboardButton(text=t(lang, "custom_proxy_gb_value", gb=gb), callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_proxy_adjust_gb_1"),
        ],
        [
            InlineKeyboardButton(text="−", callback_data="custom_proxy_adjust_months_-1"),
            InlineKeyboardButton(text=t(lang, "custom_proxy_months_value", months=months), callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_proxy_adjust_months_1"),
        ],
        [InlineKeyboardButton(text=t(lang, "custom_proxy_confirm"), callback_data="custom_proxy_confirm")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="menu_subscription")],
    ])


def custom_plan_kb(
    devices: int, months: int, lang: str = "ru", *,
    proxy_gb: int = 0, close: bool = False,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="−", callback_data="custom_adjust_devices_-1"),
            InlineKeyboardButton(text=f"📱 {devices}", callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_adjust_devices_1"),
        ],
        [
            InlineKeyboardButton(text="−", callback_data="custom_adjust_months_-1"),
            InlineKeyboardButton(text=f"🕒 {months} мес.", callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_adjust_months_1"),
        ],
        [
            InlineKeyboardButton(text="−", callback_data="custom_adjust_proxy_-1"),
            InlineKeyboardButton(text=t(lang, "custom_proxy_gb_value", gb=proxy_gb), callback_data="custom_noop"),
            InlineKeyboardButton(text="+", callback_data="custom_adjust_proxy_1"),
        ],
        [InlineKeyboardButton(text=t(lang, "custom_confirm"), callback_data="custom_confirm")],
        [InlineKeyboardButton(
            text="✖️ закрыть" if close else t(lang, "btn_back"),
            callback_data="custom_close" if close else "menu_subscription",
        )],
    ])
