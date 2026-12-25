# -*- coding: utf-8 -*-
"""Клавиатуры выбора способа оплаты и экранов платёжного потока."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t
from tariff_catalog import (
    AWG_ADDON_GB_MAX,
    AWG_ADDON_GB_MIN,
    AWG_ADDON_GB_STEP,
    PROXY_ADDON_GB_MAX,
    PROXY_ADDON_GB_MIN,
    PROXY_ADDON_GB_STEP,
)


def _proxy_toggle_rows(lang: str, code: str, selected_gb: int) -> list:
    """Тумблер прокси-аддона: выключен — одна кнопка «прокси: нет»,
    включён — степпер ±10 ГБ и кнопка «прокси: да» для снятия."""
    if not selected_gb:
        return [[InlineKeyboardButton(
            text=t(lang, "proxy_off_button"), callback_data=f"px_{code}_{PROXY_ADDON_GB_MIN}",
        )]]
    return [
        [
            InlineKeyboardButton(
                text="−",
                callback_data=f"px_{code}_{max(PROXY_ADDON_GB_MIN, selected_gb - PROXY_ADDON_GB_STEP)}",
            ),
            InlineKeyboardButton(
                text=t(lang, "proxy_gb_value", gb=selected_gb), callback_data=f"px_{code}_{selected_gb}",
            ),
            InlineKeyboardButton(
                text="+",
                callback_data=f"px_{code}_{min(PROXY_ADDON_GB_MAX, selected_gb + PROXY_ADDON_GB_STEP)}",
            ),
        ],
        [InlineKeyboardButton(
            text=t(lang, "proxy_on_button"), callback_data=f"px_{code}_0",
        )],
    ]


def _awg_toggle_rows(lang: str, code: str, selected_gb: int) -> list:
    """Степпер дополнительной AWG-квоты; 30 ГБ уже входят в базу."""
    if not selected_gb:
        return [[InlineKeyboardButton(
            text=t(lang, "awg_quota_off_button"),
            callback_data=f"awg_{code}_{AWG_ADDON_GB_MIN}",
        )]]
    return [
        [
            InlineKeyboardButton(
                text="−",
                callback_data=f"awg_{code}_{max(AWG_ADDON_GB_MIN, selected_gb - AWG_ADDON_GB_STEP)}",
            ),
            InlineKeyboardButton(
                text=t(lang, "awg_extra_gb_value", gb=selected_gb),
                callback_data=f"awg_{code}_{selected_gb}",
            ),
            InlineKeyboardButton(
                text="+",
                callback_data=f"awg_{code}_{min(AWG_ADDON_GB_MAX, selected_gb + AWG_ADDON_GB_STEP)}",
            ),
        ],
        [InlineKeyboardButton(
            text=t(lang, "awg_quota_on_button"), callback_data=f"awg_{code}_0",
        )],
    ]


def payment_method_kb(lang: str = "ru", code: str = "", *,
                      base_code: str = "", selected_gb: int = 0,
                      selected_awg_extra_gb: int = 0) -> InlineKeyboardMarkup:
    rows = []
    if base_code:
        rows.extend(_proxy_toggle_rows(lang, base_code, selected_gb))
        rows.extend(_awg_toggle_rows(lang, base_code, selected_awg_extra_gb))
    rows.extend([
        [InlineKeyboardButton(text=t(lang, "pay_stars"), callback_data=f"pay_stars_{code}")],
        [InlineKeyboardButton(text=t(lang, "pay_cards"), callback_data=f"pay_cards_{code}")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="menu_subscription")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def platega_payment_kb(url: str, lang: str = "ru", code: str = "") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "open_payment"), url=url)],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=f"buy_{code}")],
    ])


def payment_success_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Take a paid user directly to the updated subscription details."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t(lang, "btn_my_subscription"), callback_data="menu_subscription",
            style="success",
        )],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def payment_support_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_support"), url="https://t.me/deytt_support")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])
