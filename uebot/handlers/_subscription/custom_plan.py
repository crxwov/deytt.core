# -*- coding: utf-8 -*-
"""Конструктор подписки: выбор тарифа вручную, докупка устройств и времени."""

from math import ceil

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import CUSTOM_TARIFFS_BY_DEVICES
from database import Database
from keyboards import (
    custom_plan_kb,
    custom_proxy_only_kb,
    custom_upgrade_kb,
    payment_method_kb,
)
from locales import display_tariff_name, t
from states import SubscriptionStates
from tariff_catalog import CUSTOM_MAX_DEVICES, current_max_months, tariff_name_for_devices
from utils.message_manager import MessageManager

from handlers._subscription import helpers, pricing, tariffs

router = Router(name="sub_custom_plan")


async def _custom_selector_text(
    lang: str, devices: int, months: int, proxy_gb: int, tg_id: int,
) -> str:
    code = pricing.custom_purchase_code(devices, months, proxy_gb)
    purchase = await pricing.resolve_user_purchase(code, tg_id) if code else None
    tariff = purchase["tariff"] if purchase else {}
    text = t(
        lang, "custom_selector_text",
        name=display_tariff_name(tariff.get("name") or "deytt./custom"),
        devices=devices, months=months,
        proxy_gb=proxy_gb, rubles=tariff.get("rubles", 0),
    )
    if tariff:
        text += "\n" + pricing.promo_discount_details(tariff, lang)
    return text


@router.message(Command("custom"))
async def show_custom_command(message: Message, state: FSMContext):
    """Open the custom tariff builder from Telegram's /custom command."""
    lang = await helpers._language(message.from_user.id)
    await state.set_data({"custom_devices": 1, "custom_months": 1, "custom_proxy_gb": 0})
    await state.set_state(SubscriptionStates.choosing_devices)
    await message.answer(
        await _custom_selector_text(lang, 1, 1, 0, message.from_user.id),
        reply_markup=custom_plan_kb(1, 1, lang, proxy_gb=0, close=True),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "custom_close")
async def close_custom_command(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.delete()


@router.callback_query(F.data == "buy_manual")
async def start_custom_plan(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    lang = await helpers._language(callback.from_user.id)
    await state.set_data({"custom_devices": 1, "custom_months": 1, "custom_proxy_gb": 0})
    await state.set_state(SubscriptionStates.choosing_devices)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        await _custom_selector_text(lang, 1, 1, 0, callback.from_user.id),
        reply_markup=custom_plan_kb(1, 1, lang, proxy_gb=0), parse_mode="HTML",
        banner_name="tariff-custom",
    )


@router.callback_query(F.data == "custom_change_plan")
async def change_custom_plan(callback: CallbackQuery, state: FSMContext):
    """Открывает единый конструктор апгрейда текущей платной подписки."""
    user = await Database.get_user(callback.from_user.id)
    if not tariffs._active_paid_subscription(user):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    expires_at = user.get("subscription_expires_at")
    current = tariffs._subscription_device_limit(user)
    if expires_at is None or current is None or current < 1:
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    remaining_days = max(1, ceil((expires_at - helpers._utcnow()).total_seconds() / 86400))
    extra, months = 0, 0
    await callback.answer()
    await state.set_data({
        "upgrade_current": current,
        "upgrade_extra": extra,
        "upgrade_months": months,
        "upgrade_days": remaining_days,
        "upgrade_expires_label": expires_at.strftime("%d.%m.%Y"),
    })
    await _render_upgrade(callback, state)


async def _render_upgrade(callback: CallbackQuery, state: FSMContext) -> None:
    """Перерисовывает конструктор апгрейда с текущим выбором и доплатой."""
    data = await state.get_data()
    lang = await helpers._language(callback.from_user.id)
    current = int(data.get("upgrade_current") or 0)
    extra = int(data.get("upgrade_extra") or 0)
    months = int(data.get("upgrade_months") or 0)
    days = int(data.get("upgrade_days") or 0)
    tariff = pricing._upgrade_tariff(current, extra, days, months)
    code = (
        f"custom_upgrade_{current}_{current + extra}_{days}_{months}"
        if tariff else ""
    )
    purchase = await pricing.resolve_user_purchase(code, callback.from_user.id) if code else None
    display_tariff = purchase["tariff"] if purchase else tariff
    text_key = (
        "custom_upgrade_devices_text"
        if lang == "ru" and months == 0 and extra > 0 else "custom_upgrade_text"
    )
    text = t(lang, text_key, devices=current,
          name=display_tariff_name(
              display_tariff["name"] if display_tariff
              else tariff_name_for_devices(current)
          ),
          expires_at=str(data.get("upgrade_expires_label") or ""),
          extra_devices=extra, target_devices=current + extra, months=months,
          rubles=display_tariff["rubles"] if display_tariff else 0)
    if display_tariff:
        text += "\n" + pricing.promo_discount_details(display_tariff, lang)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        text,
        reply_markup=custom_upgrade_kb(extra, current + extra, months, lang),
        parse_mode="HTML",
        banner_name="tariff-custom",
    )


@router.callback_query(F.data.startswith("custom_upgrade_devices_adjust_"))
async def adjust_custom_upgrade_devices(callback: CallbackQuery, state: FSMContext):
    try:
        delta = int(callback.data.rsplit("_", 1)[1])
    except ValueError:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    data = await state.get_data()
    current, days = int(data.get("upgrade_current") or 0), int(data.get("upgrade_days") or 0)
    if not current or not days:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    extra = max(
        0,
        min(CUSTOM_MAX_DEVICES - current, int(data.get("upgrade_extra") or 0) + delta),
    )
    await callback.answer()
    await state.update_data(upgrade_extra=extra)
    await _render_upgrade(callback, state)


@router.callback_query(F.data.startswith("custom_upgrade_months_adjust_"))
async def adjust_custom_upgrade_months(callback: CallbackQuery, state: FSMContext):
    try:
        delta = int(callback.data.rsplit("_", 1)[1])
    except ValueError:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    data = await state.get_data()
    if not int(data.get("upgrade_current") or 0):
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    months = max(0, min(current_max_months(), int(data.get("upgrade_months") or 0) + delta))
    await callback.answer()
    await state.update_data(upgrade_months=months)
    await _render_upgrade(callback, state)


@router.callback_query(F.data == "custom_upgrade_confirm")
async def confirm_custom_upgrade(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    current = int(data.get("upgrade_current") or 0)
    extra = int(data.get("upgrade_extra") or 0)
    months = int(data.get("upgrade_months") or 0)
    days = int(data.get("upgrade_days") or 0)
    tariff = pricing._upgrade_tariff(current, extra, days, months)
    if not tariff:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    await callback.answer()
    await state.clear()
    lang = await helpers._language(callback.from_user.id)
    target = current + extra
    code = f"custom_upgrade_{current}_{target}_{days}_{months}"
    purchase = await pricing.resolve_user_purchase(code, callback.from_user.id)
    selected_tariff = purchase["tariff"] if purchase else tariff
    months_label = (
        t(lang, "custom_upgrade_months_value", months=months) if months
        else t(lang, "custom_upgrade_no_change")
    )
    text = t(lang, "custom_upgrade_selected",
             name=display_tariff_name(selected_tariff["name"]),
             devices=target, months_label=months_label,
             rubles=selected_tariff["rubles"])
    text += "\n" + pricing.promo_discount_details(selected_tariff, lang)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        text,
        reply_markup=payment_method_kb(lang, code), parse_mode="HTML",
        banner_name="subscription",
    )


@router.callback_query(F.data.startswith("custom_adjust_"))
async def adjust_custom_plan(callback: CallbackQuery, state: FSMContext):
    try:
        field, raw_delta = callback.data.removeprefix("custom_adjust_").rsplit("_", 1)
        delta = int(raw_delta)
    except ValueError:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    data = await state.get_data()
    limits = {
        "devices": (0, CUSTOM_MAX_DEVICES),
        "months": (1, current_max_months()),
        "proxy": (0, 200),
    }
    if field not in limits:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    key = "custom_proxy_gb" if field == "proxy" else f"custom_{field}"
    current = int(data.get(key, 0))
    minimum, maximum = limits[field]
    step = 10 if field == "proxy" else 1
    value = max(minimum, min(maximum, current + delta * step))
    await callback.answer()
    lang = await helpers._language(callback.from_user.id)
    await state.update_data(**{key: value})
    data = await state.get_data()
    devices = int(data.get("custom_devices", 1))
    months = int(data.get("custom_months", 1))
    proxy_gb = int(data.get("custom_proxy_gb", 0))
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        await _custom_selector_text(lang, devices, months, proxy_gb, callback.from_user.id),
        reply_markup=custom_plan_kb(devices, months, lang, proxy_gb=proxy_gb),
        parse_mode="HTML", banner_name="tariff-custom",
    )


@router.callback_query(F.data == "custom_proxy_only")
async def start_custom_proxy_only(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    lang = await helpers._language(callback.from_user.id)
    gb, months = 10, 1
    await state.set_data({"custom_proxy_gb": gb, "custom_proxy_months": months})
    purchase = await pricing.resolve_user_purchase(
        f"proxy_only-px{gb}x{months}", callback.from_user.id,
    )
    tariff = purchase["tariff"] if purchase else {}
    text = t(lang, "custom_proxy_only_selector_text", gb=gb, months=months,
             rubles=tariff.get("rubles", 0))
    if tariff:
        text += "\n" + pricing.promo_discount_details(tariff, lang)
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        text,
        reply_markup=custom_proxy_only_kb(gb, months, lang),
        parse_mode="HTML", banner_name="tariff-custom",
    )


@router.callback_query(F.data.startswith("custom_proxy_adjust_"))
async def adjust_custom_proxy_only(callback: CallbackQuery, state: FSMContext):
    try:
        field, raw_delta = callback.data.rsplit("_", 1)
        field = field.rsplit("_", 1)[1]
        delta = int(raw_delta)
    except ValueError:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    data = await state.get_data()
    gb = int(data.get("custom_proxy_gb", 10))
    months = int(data.get("custom_proxy_months", 1))
    if field == "gb":
        gb = max(10, min(200, gb + delta * 10))
    elif field == "months":
        months = max(1, min(current_max_months(), months + delta))
    else:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    purchase = await pricing.resolve_user_purchase(
        f"proxy_only-px{gb}x{months}", callback.from_user.id
    )
    if not purchase:
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    await callback.answer()
    await state.update_data(custom_proxy_gb=gb, custom_proxy_months=months)
    lang = await helpers._language(callback.from_user.id)
    text = t(lang, "custom_proxy_only_selector_text", gb=gb, months=months,
             rubles=purchase["tariff"]["rubles"])
    discount_details = pricing.promo_discount_details(purchase["tariff"], lang)
    if discount_details:
        text += "\n" + discount_details
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        text,
        reply_markup=custom_proxy_only_kb(gb, months, lang),
        parse_mode="HTML", banner_name="tariff-custom",
    )


@router.callback_query(F.data == "custom_proxy_confirm")
async def confirm_custom_proxy_only(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    gb = int(data.get("custom_proxy_gb", 0))
    months = int(data.get("custom_proxy_months", 0))
    code = f"proxy_only-px{gb}x{months}"
    if not await pricing.resolve_user_purchase(code, callback.from_user.id):
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    await callback.answer()
    await state.clear()
    from .buy import render_payment_screen
    if not await render_payment_screen(
        callback.bot, callback.message, callback.from_user.id, code,
    ):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)


@router.callback_query(F.data == "custom_noop")
async def custom_noop(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data == "custom_confirm")
async def choose_custom_plan(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    devices = int(data.get("custom_devices", 0))
    months = int(data.get("custom_months", 0))
    proxy_gb = int(data.get("custom_proxy_gb", 0))
    if (
        not 0 <= devices <= CUSTOM_MAX_DEVICES
        or not 1 <= months <= current_max_months()
        or (devices == 0 and proxy_gb == 0)
    ):
        await callback.answer(t("ru", "error_generic"), show_alert=True)
        return
    await callback.answer()
    await state.clear()
    lang = await helpers._language(callback.from_user.id)
    # Единый экран оплаты с тумблером прокси: тот же рендер, что и у пресетов.
    from .buy import render_payment_screen
    code = pricing.custom_purchase_code(devices, months, proxy_gb)
    if not code or not await render_payment_screen(
        callback.bot, callback.message, callback.from_user.id, code,
    ):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)


# ── Единый апгрейд подписки ────────────────────────────────────────────
# Конструктор change_custom_plan/_render_upgrade живёт выше, рядом с кнопкой
# «изменить тариф»; здесь только ценовые контракты апгрейда.
