# -*- coding: utf-8 -*-
"""Раздел «Прокси»: получение четырёх tls-ссылок и управление квотой.

Панель — источник плана (proxy_plans + tg_proxies); бот только показывает
сводку (traffic_summary) и просит выдачу дефолтного плана (issue_proxy_plan).
«Получить прокси» доступен любому активному подписчику — план идемпотентен,
повторный клик после истечения заводит новый.
"""

import logging
from html import escape

from keyboards import back_kb, keys_proxy_kb
from locales import t
from utils import admin_client
from utils.traffic_format import format_gb, friendly_server_label, traffic_bar

logger = logging.getLogger(__name__)


async def _show_proxy(callback, deps, lang: str) -> None:
    chat = getattr(getattr(callback, "message", None), "chat", None)
    if getattr(chat, "type", None) not in (None, "private"):
        await callback.answer("Откройте mtproto в личном чате", show_alert=True)
        return
    tg_id = callback.from_user.id
    try:
        summary = await admin_client.traffic_summary(tg_id)
    except admin_client.AdminPanelError as exc:
        logger.warning("[KEYS-PROXY] сводка недоступна tg_id=%s: %s", tg_id, exc)
        await deps.MessageManager.send_or_edit(
            callback.bot, callback.message.chat.id,
            t(lang, "traffic_unavailable"),
            reply_markup=back_kb("back_keys", lang), parse_mode="HTML",
            banner_name="mtproto",
        )
        return
    proxy = (summary or {}).get("proxy")
    if not proxy:
        text = t(lang, "keys_proxy_none")
    else:
        used = int(proxy.get("used_bytes") or 0)
        quota = int(proxy.get("quota_bytes") or 0)
        days = proxy.get("days_left")
        lines = [
            t(lang, "keys_proxy_title"),
            t(lang, "keys_proxy_state", bar=traffic_bar(used, quota),
              used=format_gb(used), quota=format_gb(quota),
              percent=round(used / quota * 100) if quota > 0 else 0,
              days="—" if days is None else days),
            "",
        ]
        for item in proxy.get("keys") or []:
            # вся строка — ссылка добавления прокси в Telegram
            lines.append(t(
                lang, "keys_proxy_key",
                server=escape(friendly_server_label(
                    item.get("server_name") or item.get("name"), lang, t
                )),
                used=format_gb(item.get("used_bytes")),
                link=escape(item.get("link") or "", quote=True),
            ))
        lines.append("")
        lines.append(t(lang, "keys_proxy_hint"))
        text = "\n".join(lines)
    await deps.MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id, text,
        reply_markup=keys_proxy_kb(lang, has_plan=bool(proxy)),
        parse_mode="HTML", banner_name="mtproto",
    )


async def manage_proxy(callback, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    # Если подписка активна или у пользователя уже есть прокси (например, тариф proxy_only) — пропускаем
    has_sub = False
    db_obj = getattr(deps, "Database", None)
    if db_obj is not None and hasattr(db_obj, "is_subscription_active"):
        try:
            has_sub = await db_obj.is_subscription_active(callback.from_user.id)
        except Exception:
            has_sub = False
    if not has_sub:
        summary = None
        try:
            summary = await admin_client.traffic_summary(callback.from_user.id)
        except Exception:
            pass
        if not summary or not summary.get("proxy"):
            if not await deps._require_active_subscription(callback, lang):
                return
    await _show_proxy(callback, deps, lang)


async def grant_proxy(callback, *, deps):
    """Кнопка «Получить прокси»: дефолтная квота панели на 1 месяц."""
    await callback.answer()
    chat = getattr(getattr(callback, "message", None), "chat", None)
    if getattr(chat, "type", None) not in (None, "private"):
        await callback.answer("Откройте mtproto в личном чате", show_alert=True)
        return
    lang = await deps._get_user_lang(callback.from_user.id)
    if not await deps._require_active_subscription(callback, lang):
        return
    db_obj = getattr(deps, "Database", None)
    if db_obj is not None and getattr(db_obj, "_pool", None) is not None:
        user = await db_obj.get_user(callback.from_user.id)
        if not user or user.get("blocked_at") is not None or user.get("access_type") not in {"premium", "trial"}:
            await deps.MessageManager.send_or_edit(
                callback.bot, callback.message.chat.id,
                f"{t(lang, 'proxy_grant_failed')}\n{t(lang, 'grants_support_hint')}",
                reply_markup=back_kb("back_keys", lang), parse_mode="HTML",
                banner_name="mtproto",
            )
            return
    try:
        await admin_client.issue_proxy_plan(callback.from_user.id, 1, note="self")
    except admin_client.AdminPanelError as exc:
        # Если план уже активен/выдан, не показываем ошибку пользователю, а сразу отображаем его ключи
        if "уже использована" in str(exc) or "already" in str(exc).lower():
            await _show_proxy(callback, deps, lang)
            return
        logger.error("[KEYS-PROXY] выдача не получилась tg_id=%s: %s",
                     callback.from_user.id, exc)
        await deps.MessageManager.send_or_edit(
            callback.bot, callback.message.chat.id,
            f"{t(lang, 'proxy_grant_failed')}\n{t(lang, 'grants_support_hint')}",
            reply_markup=back_kb("back_keys", lang), parse_mode="HTML",
            banner_name="mtproto",
        )
        return
    await _show_proxy(callback, deps, lang)

