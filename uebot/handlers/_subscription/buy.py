# -*- coding: utf-8 -*-
"""Экран оплаты: выбор прокси-аддона (объём ГБ) и способа оплаты плана."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from keyboards import payment_method_kb
from locales import t
from tariff_catalog import replace_awg_addon, replace_proxy_addon
from utils.message_manager import MessageManager

from handlers._subscription import helpers, pricing

router = Router(name="sub_buy")


def _offers_proxy(tariff: dict) -> bool:
    """Аддон продаётся поверх покупки подписки; докупки устройств — другой экран."""
    return not tariff.get("kind") and tariff["months"] >= 1


def _pay_code(base_code: str, tariff: dict, gb: int) -> str:
    """Полный код покупки: база + хвост аддона; срок аддона = срок подписки."""
    return replace_proxy_addon(base_code, gb, tariff["months"])


async def render_payment_screen(bot, message, user_id: int, code: str) -> bool:
    """Отрисовать экран оплаты для кода (базового или с хвостом аддона).

    False, если код покупки не разрешается — вызывающий показывает ошибку.
    """
    purchase = await pricing.resolve_user_purchase(code, user_id)
    if not purchase:
        return False
    tariff = purchase["tariff"]
    base = purchase["base_code"]
    selected_gb = purchase["proxy_addon"]["gb"] if purchase["proxy_addon"] else 0
    selected_awg_extra_gb = (
        purchase["awg_addon"]["gb"] if purchase.get("awg_addon") else 0
    )
    lang = await helpers._language(user_id)
    addon_lines = []
    if tariff.get("awg_quota_gb"):
        if purchase.get("awg_addon"):
            awg = purchase["awg_addon"]
            addon_lines.append(t(
                lang, "awg_quota_line", gb=tariff["awg_quota_gb"],
                months=tariff["months"], rubles=awg["rubles"],
            ))
        else:
            addon_lines.append(t(
                lang, "awg_included_line", gb=tariff["awg_quota_gb"],
                months=tariff["months"],
            ))
    if purchase["proxy_addon"]:
        addon = purchase["proxy_addon"]
        addon_lines.append(t(
            lang, "proxy_line", gb=addon["gb"], months=addon["months"],
            rubles=addon["rubles"],
        ))
    proxy_line = "".join(f"\n{line}" for line in addon_lines)
    # Прокси-строка встанет между устройствами и суммой: шаблон сам решает,
    # рисовать ли пустую строку при выключенном тумблере.
    text = t(
        lang,
        "payment_proxy_only_text" if tariff.get("kind") == "proxy_only" else "payment_method_text",
        name=pricing.purchase_display_name(purchase), devices=tariff["devices"],
        months=tariff["months"], rubles=tariff["rubles"],
        proxy_line=proxy_line,
    )
    discount_details = pricing.promo_discount_details(tariff, lang)
    if discount_details:
        text += "\n" + discount_details
    await MessageManager.send_or_edit(
        bot, message.chat.id, text,
        reply_markup=payment_method_kb(
            lang, code,
            base_code=code if _offers_proxy(tariff) else "",
            selected_gb=selected_gb,
            selected_awg_extra_gb=selected_awg_extra_gb,
        ),
        parse_mode="HTML", banner_name=helpers._tariff_banner(base),
    )
    return True


@router.callback_query(F.data.startswith("buy_"))
async def choose_payment_method(callback: CallbackQuery):
    code = callback.data.removeprefix("buy_")
    if not await render_payment_screen(callback.bot, callback.message,
                                       callback.from_user.id, code):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data.startswith("px_"))
async def pick_proxy_addon(callback: CallbackQuery):
    base_code, _, raw_gb = callback.data.removeprefix("px_").rpartition("_")
    try:
        gb = int(raw_gb)
    except ValueError:
        await callback.answer()
        return
    purchase = await pricing.resolve_user_purchase(base_code, callback.from_user.id)
    if not purchase or not _offers_proxy(purchase["tariff"]):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    await callback.answer()
    # Keep the other add-ons when the proxy toggle is changed, including when
    # the proxy add-on is removed (gb=0).
    code = _pay_code(base_code, purchase["tariff"], gb)
    if not await render_payment_screen(callback.bot, callback.message,
                                       callback.from_user.id, code):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)


@router.callback_query(F.data.startswith("awg_"))
async def pick_awg_addon(callback: CallbackQuery):
    code, _, raw_gb = callback.data.removeprefix("awg_").rpartition("_")
    try:
        extra_gb = int(raw_gb)
    except ValueError:
        await callback.answer()
        return
    purchase = await pricing.resolve_user_purchase(code, callback.from_user.id)
    if not purchase or not _offers_proxy(purchase["tariff"]):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    await callback.answer()
    updated_code = replace_awg_addon(
        code, extra_gb, purchase["tariff"]["months"]
    )
    if not await render_payment_screen(callback.bot, callback.message,
                                       callback.from_user.id, updated_code):
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
