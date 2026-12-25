# -*- coding: utf-8 -*-
"""Клавиатура выбора тарифа."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def tariff_kb(
    tariffs: dict, lang: str = "ru", discount_percent: int = 0,
) -> InlineKeyboardMarkup:
    plan_emojis = {
        "start": "🌱", "plus": "⚡", "pro": "💎",
        "family": "🏡", "max": "🛡", "ultra": "🚀",
    }
    rows = []
    percent = max(0, min(90, int(discount_percent or 0)))
    for code, value in tariffs.items():
        display_name = f"{plan_emojis.get(code, "💳")} {value.get("name", code.title())}"
        rubles = value.get("rubles", value.get("stars", 0))
        if percent:
            payable = max(1, round(rubles * (100 - percent) / 100))
            struck = "".join(f"{digit}\u0336" for digit in str(rubles))
            price = f"{struck} → {payable} ₽/мес. (−{percent}%)"
        else:
            price = f"{rubles} ₽/мес."
        button_text = t(
            lang,
            "plan_button_discount" if percent else "plan_button",
            name=display_name,
            devices=value.get("devices", value.get("months", 1)),
            rubles=rubles,
            price=price,
        )
        rows.append([InlineKeyboardButton(
            text=button_text,
            callback_data=f"buy_{code}",
        )])
    rows.append([InlineKeyboardButton(text=t(lang, "manual_plan_button"), callback_data="buy_manual")])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
