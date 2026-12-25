# -*- coding: utf-8 -*-
"""Выдача купленных квот после успешной оплаты: прокси-аддон и AmneziaWG.

Деньги к этому моменту уже приняты и подписка начислена, поэтому ошибка
выдачи не должна ломать сообщение об успехе: логируем и просим написать в
поддержку. Оба вызова панели идемпотентны — повтор платежа продлевает,
а не плодит дубли.
"""

import logging

from database import Database
from locales import t
from utils import admin_client
from utils.key_operations import OwnerKeysBusy, owner_key_operation

from .helpers import send_payment_message
from .pricing import awg_grant_months

logger = logging.getLogger(__name__)

GB = 2 ** 30


def _fmt_gb(nbytes: int) -> str:
    if not nbytes:
        return "∞"
    value = int(nbytes or 0) / GB
    return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}"


def _html_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _proxy_text(lang: str, issued: dict) -> str:
    if issued.get("extended") or not issued.get("keys"):
        return t(lang, "proxy_renewed_text", gb=_fmt_gb(issued.get("quota_bytes")),
                 until=(issued.get("expires_at") or "")[:10])
    lines = "\n".join(
        f'• <a href="{_html_escape(k["link"])}">{k["endpoint"]}:{k["port"]}</a>'
        for k in issued.get("keys") or []
    )
    return t(
        lang, "proxy_paid_text",
        gb=_fmt_gb(issued.get("quota_bytes")),
        until=(issued.get("expires_at") or "")[:10],
        keys=lines or t(lang, "proxy_keys_none"),
    )


def _awg_text(lang: str, plan: dict) -> str:
    # ключ не отдаём только когда у юзера уже есть действующий (или план
    # продлён) — в обоих случаях говорим про сохранение и лимит
    if plan.get("extended") or not plan.get("key"):
        return t(lang, "awg_renewed_text", gb=_fmt_gb(plan.get("quota_bytes")),
                 until=(plan.get("expires_at") or "")[:10])
    key = plan.get("key") or {}
    link = key.get("vpn_key") or key.get("config") or ""
    return t(lang, "awg_paid_text", gb=_fmt_gb(plan.get("quota_bytes")),
             until=(plan.get("expires_at") or "")[:10],
             link=_html_escape(link))


async def _enqueue_proxy_grant(operation_id: str | None, tg_id: int,
                               months: int, quota_gb: int) -> None:
    if not operation_id:
        return
    try:
        await Database.execute(
            "INSERT INTO proxy_grant_outbox (operation_id, tg_id, months, quota_gb) "
            "VALUES ($1, $2, $3, $4) ON CONFLICT (operation_id) DO NOTHING",
            operation_id, tg_id, months, quota_gb,
        )
    except Exception:  # noqa: BLE001
        logger.exception("[GRANTS] не удалось записать outbox operation=%s", operation_id)


async def _finish_proxy_grant(operation_id: str | None, error: str | None = None) -> None:
    if not operation_id:
        return
    try:
        await Database.execute(
            "UPDATE proxy_grant_outbox SET state=$1, attempts=attempts+1, last_error=$2, updated_at=NOW() "
            "WHERE operation_id=$3 AND state='pending'",
            "done" if error is None else "pending", error, operation_id,
        )
    except Exception:  # noqa: BLE001
        logger.exception("[GRANTS] не удалось обновить outbox operation=%s", operation_id)


async def _enqueue_awg_grant(operation_id: str | None, tg_id: int,
                             months: int, quota_gb: int) -> None:
    if not operation_id:
        return
    try:
        await Database.execute(
            "INSERT INTO awg_grant_outbox (operation_id, tg_id, months, quota_gb) "
            "VALUES ($1, $2, $3, $4) ON CONFLICT (operation_id) DO NOTHING",
            operation_id, tg_id, months, quota_gb,
        )
    except Exception:  # noqa: BLE001
        logger.exception("[GRANTS] не удалось записать AWG outbox operation=%s", operation_id)


async def _finish_awg_grant(operation_id: str | None, error: str | None = None) -> None:
    if not operation_id:
        return
    try:
        await Database.execute(
            "UPDATE awg_grant_outbox SET state=$1, attempts=attempts+1, last_error=$2, updated_at=NOW() "
            "WHERE operation_id=$3 AND state='pending'",
            "done" if error is None else "pending", error, operation_id,
        )
    except Exception:  # noqa: BLE001
        logger.exception("[GRANTS] не удалось обновить AWG outbox operation=%s", operation_id)


async def reconcile_proxy_grants() -> None:
    """Повторить оплаченные выдачи, если панель была недоступна."""
    for table, issue, finish in (
        ("proxy_grant_outbox", admin_client.issue_proxy_plan, _finish_proxy_grant),
        ("awg_grant_outbox", admin_client.issue_awg_plan, _finish_awg_grant),
    ):
        try:
            rows = await Database.fetch(
                f"SELECT operation_id, tg_id, months, quota_gb FROM {table} "
                "WHERE state='pending' ORDER BY created_at LIMIT 20"
            )
        except Exception:
            continue
        for row in rows:
            operation_id = str(row["operation_id"])
            tg_id = int(row["tg_id"])
            try:
                async with owner_key_operation(tg_id):
                    try:
                        pending = await Database.fetchrow(
                            f"SELECT 1 FROM {table} WHERE operation_id=$1 AND state='pending'",
                            operation_id,
                        )
                    except Exception:
                        logger.exception("[GRANTS] не удалось проверить очередь перед повторной выдачей")
                        continue
                    if not pending:
                        continue
                    try:
                        await issue(tg_id, int(row["months"]), int(row["quota_gb"]), operation_id=operation_id)
                    except admin_client.AdminPanelError as exc:
                        await finish(operation_id, str(exc)[:255])
                    else:
                        await finish(operation_id)
            except OwnerKeysBusy:
                continue


async def issue_paid_plans(bot, chat_id: int, tg_id: int, lang: str,
                           purchase: dict, operation_id: str | None = None) -> None:
    """Grant AWG for paid subscription months and proxy only for its add-on."""
    tariff = purchase["tariff"]
    addon = purchase["proxy_addon"]
    base_purchase = not tariff.get("kind")
    proxy_purchase = bool(addon) and (base_purchase or tariff.get("kind") == "proxy_only")
    problems = []
    if proxy_purchase:
        await _enqueue_proxy_grant(
            operation_id, tg_id, addon["months"], addon["gb"],
        )
        try:
            kwargs = {"operation_id": operation_id} if operation_id else {}
            response = await admin_client.issue_proxy_plan(
                tg_id, addon["months"], addon["gb"], **kwargs,
            )
            await send_payment_message(
                bot, chat_id, _proxy_text(lang, response.get("issued") or {}),
                parse_mode="HTML", disable_web_page_preview=True,
            )
            await _finish_proxy_grant(operation_id)
        except admin_client.AdminPanelError as exc:
            logger.error("[GRANTS] прокси не выдан tg_id=%s: %s", tg_id, exc)
            problems.append(t(lang, "proxy_grant_failed"))
            await _finish_proxy_grant(operation_id, str(exc)[:255])
    if months := awg_grant_months(tariff):
        quota_gb = int(tariff.get("awg_quota_gb") or 30)
        await _enqueue_awg_grant(operation_id, tg_id, months, quota_gb)
        try:
            kwargs = {"operation_id": operation_id} if operation_id else {}
            response = await admin_client.issue_awg_plan(
                tg_id, months, quota_gb, **kwargs,
            )
            plan = response.get("plan") or {}
            if plan:
                await send_payment_message(
                    bot, chat_id, _awg_text(lang, plan),
                    parse_mode="HTML", disable_web_page_preview=True,
                )
            await _finish_awg_grant(operation_id)
        except admin_client.AdminPanelError as exc:
            logger.error("[GRANTS] AWG не выдан tg_id=%s: %s", tg_id, exc)
            problems.append(t(lang, "awg_grant_failed"))
            await _finish_awg_grant(operation_id, str(exc)[:255])
    if problems:
        await send_payment_message(
            bot, chat_id, "\n".join(problems) + "\n" + t(lang, "grants_support_hint"),
            parse_mode="HTML",
        )

    # Начисление 10% скидки пригласителю на следующее продление
    try:
        from database import Database
        inviter_tg_id = await Database.reward_referral_on_payment(tg_id, discount_percent=10)
        if inviter_tg_id:
            try:
                await bot.send_message(
                    inviter_tg_id,
                    "друг по вашей ссылке оформил подписку. вам начислена скидка 10% на следующее продление.",
                )
            except Exception as notify_exc:
                logger.warning("[REFERRAL] notification failed for inviter %s: %s", inviter_tg_id, notify_exc)
    except Exception as reward_exc:
        logger.error("[REFERRAL] error rewarding inviter for tg_id=%s: %s", tg_id, reward_exc)



async def issue_promo_plans(bot, chat_id: int, tg_id: int, lang: str,
                            months: int, days: int | None = None,
                            unlimited_traffic: bool = False) -> None:
    """Промо-подписка получает прокси «сами по себе»: план на дефолтную квоту
    панели без всякой покупки. Повторная активация продлевает и копит."""
    try:
        response = await admin_client.issue_proxy_plan(
            tg_id, months, note="promo", days=days,
            unlimited_traffic=unlimited_traffic,
        )
        await bot.send_message(
            chat_id, _proxy_text(lang, response.get("issued") or {}),
            parse_mode="HTML", disable_web_page_preview=True,
        )
    except admin_client.AdminPanelError as exc:
        logger.error("[GRANTS] промо-прокси не выдан tg_id=%s: %s", tg_id, exc)
        await bot.send_message(
            chat_id, t(lang, "proxy_grant_failed") + "\n" + t(lang, "grants_support_hint"),
            parse_mode="HTML",
        )
