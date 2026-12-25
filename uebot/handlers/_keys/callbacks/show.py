"""Показ раздела «мои ключи» и его секций."""

import logging

from utils import admin_client

logger = logging.getLogger(__name__)

async def show_my_keys(callback, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    if await deps._require_active_subscription(callback, lang):
        await deps._show_keys_section(callback.bot, callback.message.chat.id, tg_id, lang)


async def show_keys_section(bot, chat_id: int, tg_id: int, lang: str, *, deps):
    clients = await deps.Database.get_user_clients(tg_id)
    try:
        sub_token = await deps.Database.get_sub_token(tg_id)
    except Exception:
        sub_token = None
    has_hysteria = bool(sub_token) or any(
        client.get("type") == "hysteria" and client.get("config")
        for client in clients
    )
    has_awg15 = any(
        client.get("type") == "wireguard" and client.get("config")
        for client in clients
    )
    has_awg31 = any(
        client.get("type") == "wireguard31" and client.get("config")
        for client in clients
    )
    has_connect = bool(sub_token or clients)
    try:
        summary = await admin_client.traffic_summary(tg_id)
    except admin_client.AdminPanelError as exc:
        logger.warning("[KEYS] MTProto status unavailable tg_id=%s: %s", tg_id, exc)
        has_mtproto = None
    else:
        has_mtproto = bool(summary and summary.get("proxy"))

    active_status = deps.t(lang, "keys_active")
    inactive_status = deps.t(lang, "keys_inactive")
    unknown_status = deps.t(lang, "keys_status_unknown")
    mtproto_status = (
        active_status if has_mtproto else inactive_status
    ) if has_mtproto is not None else unknown_status
    status_lines = [
        deps.t(lang, "keys_connect_status", status=active_status if has_connect else inactive_status),
        deps.t(lang, "keys_hysteria_status", status=active_status if has_hysteria else inactive_status),
        deps.t(lang, "keys_awg15_status", status=active_status if has_awg15 else inactive_status),
        deps.t(lang, "keys_awg31_status", status=active_status if has_awg31 else inactive_status),
        deps.t(lang, "keys_mtproto_status", status=mtproto_status),
    ]
    has_keys = has_connect or has_hysteria or has_awg15 or has_awg31 or (has_mtproto is True)
    if has_keys:
        note = deps.t(lang, "keys_protocol_note")
        mtproto_note = deps.t(lang, "keys_mtproto_note")
        body = f"{note}\n\n{mtproto_note}".strip() if mtproto_note else note
        keyboard = deps.keys_created_kb(lang=lang)
    else:
        body = deps.t(lang, "keys_empty_text")
        keyboard = deps.keys_empty_kb(lang)
    status_text = "\n".join(status_lines)
    text = f"{deps.t(lang, 'keys_title')}\n\n{status_text}\n\n{body}"
    await deps.MessageManager.send_or_edit(
        bot, chat_id, text, reply_markup=keyboard, parse_mode="HTML",
        banner_name="keys",
    )
