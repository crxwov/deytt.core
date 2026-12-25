# -*- coding: utf-8 -*-
"""Клавиатура главного меню бота: кнопки «мои ключи», покупка, рефералы, промокод."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def main_menu_kb(
    lang: str = "ru", has_subscription: bool = False,
    has_custom_subscription: bool = False,
) -> InlineKeyboardMarkup:
    """Минимальное главное меню: ключи, покупка, рефералы и промокод."""
    buy_button = InlineKeyboardButton(
        text=t(lang, "btn_my_subscription") if has_custom_subscription else t(lang, "btn_buy_subscription"),
        callback_data="menu_subscription",
        **({} if has_subscription else {"style": "success"}),
    )
    referral_button = InlineKeyboardButton(
        text=t(lang, "btn_referral"), callback_data="menu_referral",
    )
    buttons = []
    if has_subscription:
        buttons.append([
            InlineKeyboardButton(
                text=t(lang, "btn_my_keys"), callback_data="menu_keys",
                **({"style": "primary"} if has_custom_subscription else {}),
            )
        ])
    buttons.append([buy_button] if not has_subscription else [buy_button, referral_button])
    if not has_subscription:
        buttons.append([referral_button])
    buttons.extend([
        [InlineKeyboardButton(text=t(lang, "btn_promo_code"), callback_data="menu_promo"), InlineKeyboardButton(text=t(lang, "btn_info"), callback_data="menu_info")],
        [InlineKeyboardButton(text=t(lang, "btn_settings"), callback_data="menu_settings")],
        [InlineKeyboardButton(text=t(lang, "btn_support"), url="https://t.me/deytt_support")],
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)
