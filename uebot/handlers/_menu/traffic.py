# -*- coding: utf-8 -*-
"""«Мой трафик» — расход прокси-квоты и AmneziaWG (учёт ведёт панель)."""

import logging
from collections import defaultdict
from html import escape

from aiogram import F, Router
from aiogram.types import CallbackQuery

from keyboards import back_kb
from locales import t
from utils import admin_client
from utils.message_manager import MessageManager
from utils.traffic_format import format_gb, friendly_server_label, traffic_bar

from handlers._menu import common as _common

logger = logging.getLogger(__name__)
router = Router(name="menu_traffic")

def _quota_lines(lang: str, data: dict, key: str) -> str:
    used = int(data.get("used_bytes") or 0)
    quota = int(data.get("quota_bytes") or 0)
    days = data.get("days_left")
    percent = round(used / quota * 100) if quota > 0 else 0
    lines = [t(
        lang, key, bar=traffic_bar(used, quota), used=format_gb(used),
        quota=format_gb(quota), percent=percent,
        days="—" if days is None else days,
    )]
    items = data.get("keys") or []
    if key == "traffic_awg":
        usage_by_region = defaultdict(int)
        for item in items:
            label = friendly_server_label(
                item.get("server_name") or item.get("name"), lang, t
            )
            usage_by_region[label] += int(item.get("used_bytes") or 0)
        for label, region_used in sorted(usage_by_region.items()):
            lines.append(t(
                lang, "traffic_awg_key", server=escape(label),
                used=format_gb(region_used),
            ))
        return "\n".join(lines)

    for item in items:
        # у mtproto-ключей есть tg://-ссылка — строка сразу «добавить mtproto»;
        # внутреннее имя сервера заменяем на короткое название страны
        lines.append(t(lang, f"{key}_key",
                       server=escape(friendly_server_label(
                           item.get("server_name") or item.get("name"), lang, t
                       )),
                       used=format_gb(item.get("used_bytes")),
                       conns=item.get("curr_connects", "—"),
                       link=escape(item.get("link") or "", quote=True)))
    return "\n".join(lines)


@router.callback_query(F.data == "menu_traffic")
async def show_traffic(callback: CallbackQuery):
    await callback.answer()
    lang = await _common._get_user_lang(callback.from_user.id)
    try:
        summary = await admin_client.traffic_summary(callback.from_user.id)
    except admin_client.AdminPanelError as exc:
        logger.warning("[TRAFFIC] сводка недоступна tg_id=%s: %s", callback.from_user.id, exc)
        summary = None
    if summary is None:
        await MessageManager.send_or_edit(
            callback.bot, callback.message.chat.id,
            t(lang, "traffic_unavailable"),
            reply_markup=back_kb("back_keys", lang), parse_mode="HTML", banner_name="traffic",
        )
        return
    proxy = summary.get("proxy")
    awg = summary.get("awg")
    parts = [t(lang, "traffic_title")]
    parts.append(proxy and _quota_lines(lang, proxy, "traffic_proxy")
                 or t(lang, "traffic_proxy_none"))
    parts.append(awg and _quota_lines(lang, awg, "traffic_awg")
                 or t(lang, "traffic_awg_none"))
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        "\n\n".join(parts),
        reply_markup=back_kb("back_keys", lang), parse_mode="HTML", banner_name="traffic",
    )
