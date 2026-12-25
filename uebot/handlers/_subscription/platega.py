# -*- coding: utf-8 -*-
"""Карточные платежи через Platega: выставление счёта, callback сервиса и таймауты."""

import asyncio
import logging
import re
import secrets
from decimal import Decimal

from aiogram import F, Router
from aiogram.types import CallbackQuery
from aiohttp import web
from config import PLATEGA_PAYMENT_TIMEOUT_SECONDS
from database import Database
from handlers._subscription import grants, helpers, pricing
from keyboards import back_kb, payment_success_kb, platega_payment_kb
from locales import t
from payments.platega import (
    PlategaError,
    create_payment,
    get_payment_status,
    get_transaction,
    matches_payment_amount,
    parse_payload as parse_payload,
    parse_payload_details,
)
from utils import admin_client
from utils.key_operations import OwnerKeysBusy, owner_key_operation
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)
router = Router(name="sub_platega")

_platega_expiry_tasks: dict[str, asyncio.Task] = {}
_TRANSACTION_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _cancel_platega_expiry(transaction_id: str) -> None:
    task = _platega_expiry_tasks.pop(transaction_id, None)
    if task and not task.done():
        task.cancel()


async def _platega_notification_sent(tg_id: int, transaction_id: str) -> bool:
    row = await Database.fetchrow(
        "SELECT 1 FROM user_actions WHERE tg_id=$1 "
        "AND action_type='subscription_paid_platega_notified' AND payload=$2 LIMIT 1",
        tg_id,
        transaction_id,
    )
    return row is not None


async def _finish_platega_reversal(tg_id: int, transaction_id: str, reason: str) -> None:
    await admin_client.revoke_user_plans(tg_id, reason=f"platega:{reason}")
    await Database.complete_external_paid_reversal(transaction_id)
    await Database.log_action(tg_id, "subscription_revoked_platega", reason.upper())


async def reconcile_platega_reversals() -> None:
    """Retry confirmed revocations even after the provider stops delivering."""
    try:
        rows = await Database.fetch(
            "SELECT tg_id, telegram_charge_id FROM payments WHERE reversal_cleanup_pending "
            "AND telegram_charge_id LIKE 'platega:%' ORDER BY reversed_at LIMIT 20",
        )
    except Exception:
        logger.exception("Не удалось прочитать очередь отзывов Platega")
        return
    for row in rows:
        transaction_id = row["telegram_charge_id"].removeprefix("platega:")
        try:
            async with owner_key_operation(row["tg_id"]):
                tg_id = await Database.revoke_external_paid_subscription(transaction_id)
                if tg_id is not None:
                    await _finish_platega_reversal(tg_id, transaction_id, "reversal-retry")
        except OwnerKeysBusy:
            continue
        except Exception:
            logger.exception("Не удалось завершить отзыв Platega: %s", transaction_id)


async def _notify_platega_expired(bot, tg_id: int, transaction_id: str) -> None:
    try:
        await asyncio.sleep(PLATEGA_PAYMENT_TIMEOUT_SECONDS)
        status = await get_payment_status(transaction_id)
        if status == "CONFIRMED":
            return
        lang = await helpers._language(tg_id)
        await bot.send_message(
            tg_id,
            t(lang, "payment_expired"),
            reply_markup=back_kb("menu_subscription", lang),
            parse_mode="HTML",
        )
    except asyncio.CancelledError:
        raise
    except PlategaError:
        logger.warning("Не удалось проверить истёкший платёж Platega: %s", transaction_id)
    finally:
        if _platega_expiry_tasks.get(transaction_id) is asyncio.current_task():
            _platega_expiry_tasks.pop(transaction_id, None)


@router.callback_query(F.data.startswith("pay_cards_"))
async def create_platega_payment(callback: CallbackQuery):
    code = callback.data.removeprefix("pay_cards_")
    purchase = await pricing.resolve_user_purchase(code, callback.from_user.id)
    if not purchase:
        await callback.answer(t("ru", "payment_unavailable"), show_alert=True)
        return
    tariff = purchase["tariff"]
    lang = await helpers._language(callback.from_user.id)
    try:
        quote_id = await Database.create_checkout_quote(
            callback.from_user.id, code, purchase, "platega",
        )
        payment = await create_payment(
            tg_id=callback.from_user.id,
            username=callback.from_user.username or "user",
            tariff=tariff,
            tariff_code=code,
            quote_id=quote_id,
        )
    except PlategaError:
        logger.exception("Не удалось создать платёж Platega")
        await callback.answer(t(lang, "payment_unavailable"), show_alert=True)
        return
    await callback.answer()
    payment_text = t(
        lang,
        "payment_link_proxy_only_created" if tariff.get("kind") == "proxy_only" else "payment_link_created",
        name=pricing.purchase_display_name(purchase),
        devices=tariff["devices"],
        gb=(purchase["proxy_addon"] or {}).get("gb", 0),
        months=tariff["months"],
        rubles=tariff["rubles"],
    )
    discount_details = pricing.promo_discount_details(tariff, lang)
    if discount_details:
        payment_text += "\n" + discount_details
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, payment_text,
        reply_markup=platega_payment_kb(payment.redirect_url, lang, code), parse_mode="HTML",
        banner_name="payment_created",
    )
    _cancel_platega_expiry(payment.transaction_id)
    _platega_expiry_tasks[payment.transaction_id] = asyncio.create_task(
        _notify_platega_expired(callback.bot, callback.from_user.id, payment.transaction_id)
    )


async def handle_platega_callback(request: web.Request, bot) -> web.Response:
    """Validates and applies Platega's transaction callback."""
    from config import PLATEGA_MERCHANT_ID, PLATEGA_SECRET

    merchant = request.headers.get("X-MerchantId", "")
    secret = request.headers.get("X-Secret", "")
    if not (
        PLATEGA_MERCHANT_ID
        and PLATEGA_SECRET
        and secrets.compare_digest(merchant, PLATEGA_MERCHANT_ID)
        and secrets.compare_digest(secret, PLATEGA_SECRET)
    ):
        return web.json_response({"ok": False}, status=401)

    try:
        payload = await request.json()
    except (TypeError, ValueError):
        return web.json_response({"ok": False}, status=400)

    if not isinstance(payload, dict):
        return web.json_response({"ok": False}, status=400)
    transaction_id = payload.get("id")
    status = payload.get("status")
    if (
        not isinstance(transaction_id, str)
        or not _TRANSACTION_ID_RE.fullmatch(transaction_id)
        or status not in ("CONFIRMED", "CANCELED", "CHARGEBACKED")
    ):
        return web.json_response({"ok": False}, status=400)

    try:
        transaction = await get_transaction(transaction_id)
    except PlategaError:
        logger.exception("Не удалось проверить callback Platega: %s", transaction_id)
        return web.json_response({"ok": False}, status=503)
    if transaction.status != status:
        logger.warning("Callback Platega отклонён: статус транзакции не совпал")
        return web.json_response({"ok": False}, status=400)

    parsed = parse_payload_details(transaction.payload)
    if parsed is None:
        if status == "CONFIRMED":
            return web.json_response({"ok": False}, status=400)
        return await _apply_platega_event(bot, transaction_id, transaction, parsed)
    try:
        async with owner_key_operation(parsed[0]):
            return await _apply_platega_event(bot, transaction_id, transaction, parsed)
    except OwnerKeysBusy:
        return web.json_response({"ok": False}, status=503)


async def _apply_platega_event(
    bot, transaction_id: str, transaction, parsed: tuple[int, str, str | None] | None,
) -> web.Response:
    status = transaction.status
    if status in {"CANCELED", "CHARGEBACKED"}:
        _cancel_platega_expiry(transaction_id)
        tg_id, code, _quote = parsed if parsed else (None, None, None)
        purchase = await pricing.resolve_user_purchase(code, tg_id) if parsed else None
        revoked_tg_id = await Database.revoke_external_paid_subscription(transaction_id)
        await helpers.notify_support_payment(
            bot,
            event_key=f"platega:{transaction_id}:{status}",
            tg_id=tg_id,
            provider="Platega",
            status="Отменён" if status == "CANCELED" else "Оспорен / chargeback",
            amount=transaction.amount,
            currency=transaction.currency,
            transaction_id=transaction_id,
            purchase=purchase,
            purchase_code=code,
            product_name=pricing.purchase_display_name(purchase) if purchase else None,
            commission=getattr(transaction, "commission", None),
        )
        if revoked_tg_id is not None:
            try:
                await _finish_platega_reversal(revoked_tg_id, transaction_id, status.lower())
            except admin_client.AdminPanelError:
                logger.exception(
                    "Не удалось отозвать планы после отзыва Platega: %s", transaction_id
                )
                return web.json_response({"ok": False}, status=503)
        if status == "CHARGEBACKED":
            logger.warning("Получен chargeback Platega: %s", transaction_id)
        else:
            logger.info("Платёж Platega отменён: %s", transaction_id)
        return web.json_response({"ok": True})

    tg_id, code, quote_id = parsed
    reference = f"q:{quote_id}" if quote_id else code
    resolved = await pricing.resolve_checkout_reference(reference, tg_id, "platega")
    quote_mismatch = bool(quote_id and resolved and resolved[0] != code)
    if quote_mismatch:
        resolved = None
    purchase = resolved[1] if resolved else None
    tariff = purchase["tariff"] if purchase else None
    if (
        not tariff
        or transaction.currency != "RUB"
        or not matches_payment_amount(transaction, Decimal(str(tariff["rubles"])))
    ):
        issue = (
            "quote_mismatch" if quote_mismatch else
            "quote_missing" if quote_id and not resolved else
            "purchase_missing" if not purchase else
            "currency_mismatch" if transaction.currency != "RUB" else
            "amount_mismatch"
        )
        try:
            await Database.record_unmatched_paid_payment(
                tg_id, f"platega:{transaction_id}", transaction.amount,
                transaction.currency, issue, quote_id,
            )
        except Exception:
            logger.exception("Не удалось сохранить неподтверждённый платёж Platega")
            return web.json_response({"ok": False}, status=503)
        _cancel_platega_expiry(transaction_id)
        await helpers.notify_support_payment(
            bot,
            event_key=f"platega:{transaction_id}:CONFIRMED",
            tg_id=tg_id,
            provider="Platega",
            status="Оплачен — тариф требует проверки",
            amount=transaction.amount,
            currency=transaction.currency,
            transaction_id=transaction_id,
            purchase=None,
            purchase_code=code,
            commission=getattr(transaction, "commission", None),
        )
        if not await _platega_notification_sent(tg_id, transaction_id):
            lang = await helpers._language(tg_id)
            if await helpers.send_payment_message(bot, tg_id, t(lang, "grants_support_hint"), parse_mode="HTML"):
                await Database.log_action(
                    tg_id, "subscription_paid_platega_notified", transaction_id,
                )
        return web.json_response({"ok": True})

    applied = await pricing._record_purchase(
        Database.record_external_paid_subscription,
        tg_id,
        transaction_id,
        purchase["base_code"],
        tariff["rubles"],
        tariff,
        operation_id=f"platega:{transaction_id}",
        paid_amount=transaction.amount,
        currency=transaction.currency,
        checkout_quote_id=quote_id,
    )
    payment_outcome = {"entitlement_status": "recorded", "reversed_at": None}
    if not applied:
        payment_outcome = await Database.fetchrow(
            "SELECT entitlement_status, reversed_at FROM payments WHERE telegram_charge_id=$1",
            f"platega:{transaction_id}",
        )
        if payment_outcome is None:
            return web.json_response({"ok": False}, status=503)
    needs_review = (
        payment_outcome.get("entitlement_status") != "recorded"
        or payment_outcome.get("reversed_at") is not None
    )
    _cancel_platega_expiry(transaction_id)
    if applied:
        await Database.log_action(tg_id, "subscription_paid_platega", purchase["base_code"])
    await helpers.notify_support_payment(
        bot,
        event_key=f"platega:{transaction_id}:CONFIRMED",
        tg_id=tg_id,
        provider="Platega",
        status="Оплачен — начисление требует проверки" if needs_review else "Оплачен",
        amount=transaction.amount,
        currency=transaction.currency,
        transaction_id=transaction_id,
        purchase=purchase,
        purchase_code=code,
        product_name=pricing.purchase_display_name(purchase),
        commission=getattr(transaction, "commission", None),
    )
    if not await _platega_notification_sent(tg_id, transaction_id):
        lang = await helpers._language(tg_id)
        if needs_review:
            sent = await helpers.send_payment_message(bot, tg_id, t(lang, "grants_support_hint"), parse_mode="HTML")
        else:
            sent = await helpers.send_payment_message(
                bot, tg_id, t(lang, "payment_success_devices", devices=tariff["devices"])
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
            )
        if sent:
            await Database.log_action(
                tg_id, "subscription_paid_platega_notified", transaction_id,
            )
    else:
        logger.info("Повторный callback Platega уже обработан: %s", transaction_id)
    if applied:
        lang = await helpers._language(tg_id)
        await grants.issue_paid_plans(
            bot, tg_id, tg_id, lang, purchase,
            operation_id=f"platega:{transaction_id}",
        )
    return web.json_response({"ok": True})
