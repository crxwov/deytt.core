# -*- coding: utf-8 -*-
"""Оплата подписки через Telegram Stars: invoice, pre_checkout и успешная оплата."""

import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery
from database import Database
from handlers._subscription import grants, helpers, pricing
from keyboards import payment_success_kb
from locales import t
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)
router = Router(name="sub_stars")


@router.callback_query(F.data.startswith("pay_stars_"))
async def create_invoice(callback: CallbackQuery):
    code = callback.data.removeprefix("pay_stars_")
    purchase = await pricing.resolve_user_purchase(code, callback.from_user.id)
    if not purchase:
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    quote_id = await Database.create_checkout_quote(
        callback.from_user.id, code, purchase, "stars",
    )
    tariff = purchase["tariff"]
    await callback.answer()
    lang = await helpers._language(callback.from_user.id)
    await helpers.cleanup_pending_invoice(callback.bot, callback.message.chat.id)
    description = t(lang, "invoice_description", name=pricing.purchase_display_name(purchase), devices=tariff["devices"], months=tariff["months"])
    discount_details = pricing.promo_discount_details(tariff, lang, html=False)
    if discount_details:
        description += "\n" + discount_details
    if purchase["proxy_addon"]:
        addon = purchase["proxy_addon"]
        description += "\n" + t(lang, "proxy_line", gb=addon["gb"], months=addon["months"], rubles=addon["rubles"]).strip()
    invoice_message = await callback.bot.send_invoice(
        chat_id=callback.message.chat.id,
        title=t(lang, "invoice_title", name=pricing.purchase_display_name(purchase), devices=tariff["devices"], months=tariff["months"]),
        description=description,
        payload=f"{helpers.PAYLOAD_PREFIX}q:{quote_id}", currency="XTR",
        prices=[LabeledPrice(label=t(lang, "invoice_label", name=pricing.purchase_display_name(purchase), devices=tariff["devices"], months=tariff["months"]), amount=tariff["stars"])],
    )
    helpers._pending_invoices[callback.message.chat.id] = invoice_message.message_id


@router.pre_checkout_query(F.invoice_payload.startswith(helpers.PAYLOAD_PREFIX))
async def approve_checkout(query: PreCheckoutQuery):
    reference = query.invoice_payload.removeprefix(helpers.PAYLOAD_PREFIX)
    tg_id = getattr(getattr(query, "from_user", None), "id", 0)
    resolved = await pricing.resolve_checkout_reference(reference, tg_id, "stars")
    purchase = resolved[1] if resolved else None
    tariff = purchase["tariff"] if purchase else None
    await query.answer(
        ok=pricing._stars_payment_matches(tariff, query.currency, query.total_amount),
        error_message=t("ru", "payment_unavailable"),
    )


@router.message(F.successful_payment)
async def accept_successful_payment(message: Message):
    payment = message.successful_payment
    if not payment.invoice_payload.startswith(helpers.PAYLOAD_PREFIX):
        return
    reference = payment.invoice_payload.removeprefix(helpers.PAYLOAD_PREFIX)
    resolved = await pricing.resolve_checkout_reference(reference, message.from_user.id, "stars")
    checkout_code, purchase, quote_id = resolved if resolved else (
        reference, None, reference[2:] if reference.startswith("q:") else None,
    )
    tariff = purchase["tariff"] if purchase else None
    if not pricing._stars_payment_matches(tariff, payment.currency, payment.total_amount):
        try:
            await Database.record_unmatched_paid_payment(
                message.from_user.id, payment.telegram_payment_charge_id,
                payment.total_amount, payment.currency,
                "quote_missing" if reference.startswith("q:") and not purchase else
                "purchase_missing" if not purchase else "amount_mismatch",
                quote_id,
            )
        except (ValueError, TypeError):
            logger.exception("Не удалось сохранить неподтверждённый платёж Stars")
            return
        await helpers.notify_support_payment(
            message.bot,
            event_key=f"stars:{payment.telegram_payment_charge_id}:SUCCESSFUL",
            tg_id=message.from_user.id,
            user=message.from_user,
            provider="Telegram Stars",
            status="Оплачен — начисление требует проверки",
            amount=payment.total_amount,
            currency=payment.currency,
            transaction_id=payment.telegram_payment_charge_id,
            purchase=None,
            purchase_code=checkout_code,
            paid_at=getattr(message, "date", None),
        )
        await helpers.cleanup_pending_invoice(message.bot, message.chat.id)
        lang = await helpers._language(message.from_user.id)
        await MessageManager.send_or_edit(
            message.bot, message.chat.id,
            t(lang, "grants_support_hint"), parse_mode="HTML",
        )
        return
    applied = await pricing._record_purchase(
        Database.record_paid_subscription, message.from_user.id,
        payment.telegram_payment_charge_id, purchase["base_code"],
        payment.total_amount, tariff,
        operation_id=f"stars:{payment.telegram_payment_charge_id}",
        checkout_quote_id=quote_id,
    )
    payment_outcome = {"entitlement_status": "recorded", "reversed_at": None}
    if not applied:
        payment_outcome = await Database.fetchrow(
            "SELECT entitlement_status, reversed_at FROM payments WHERE telegram_charge_id=$1",
            payment.telegram_payment_charge_id,
        )
    needs_review = payment_outcome is None or (
        payment_outcome.get("entitlement_status") == "needs_review"
        or payment_outcome.get("reversed_at") is not None
    )
    if not applied and not needs_review:
        logger.info("Повторное уведомление об уже учтённом платеже проигнорировано")
    await helpers.notify_support_payment(
        message.bot,
        event_key=f"stars:{payment.telegram_payment_charge_id}:SUCCESSFUL",
        tg_id=message.from_user.id,
        user=message.from_user,
        provider="Telegram Stars",
        status="Оплачен — начисление требует проверки" if needs_review else "Оплачен",
        amount=payment.total_amount,
        currency=payment.currency,
        transaction_id=payment.telegram_payment_charge_id,
        purchase=purchase,
        purchase_code=checkout_code,
        product_name=pricing.purchase_display_name(purchase),
        paid_at=getattr(message, "date", None),
    )
    if not applied:
        if needs_review:
            await helpers.cleanup_pending_invoice(message.bot, message.chat.id)
            lang = await helpers._language(message.from_user.id)
            await MessageManager.send_or_edit(
                message.bot, message.chat.id,
                t(lang, "grants_support_hint"), parse_mode="HTML",
            )
        return
    await Database.log_action(message.from_user.id, "subscription_paid", purchase["base_code"])
    await helpers.cleanup_pending_invoice(message.bot, message.chat.id)
    lang = await helpers._language(message.from_user.id)
    await MessageManager.send_or_edit(
        message.bot, message.chat.id,
        t(lang, "payment_success_devices", devices=tariff["devices"])
        if tariff.get("kind") == "devices" or (
            tariff.get("kind") == "upgrade" and not tariff["months"]
        ) else t(
            lang,
            "payment_success_proxy_only" if tariff.get("kind") == "proxy_only" else "payment_success",
            name=pricing.purchase_display_name(purchase),
            devices=tariff["devices"],
            months=tariff["months"],
        ),
        reply_markup=payment_success_kb(lang), parse_mode="HTML",
        banner_name="subscription",
    )
    await grants.issue_paid_plans(
        message.bot, message.chat.id, message.from_user.id, lang, purchase,
        operation_id=f"stars:{payment.telegram_payment_charge_id}",
    )
