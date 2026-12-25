"""Ответы support-группы пользователям с открытыми тикетами."""

import html
import re


async def handle_group_messages(message, *, deps):
    if not message.reply_to_message:
        return
    try:
        original_text = message.reply_to_message.text or ""
        match = re.search(r"id:\s*(\d+)", original_text, re.IGNORECASE)
        if not match:
            deps.logger.warning("[SUPPORT] Не удалось извлечь user_id из ответа на тикет")
            return
        user_id = int(match.group(1))
        ticket = await deps.Database.get_open_ticket(user_id)
        if not ticket:
            deps.logger.info("[SUPPORT] Тикет пользователя %s уже закрыт", user_id)
            return
        reply = message.text or message.caption or "(медиа без текста)"
        reply_text = (
            "🛡️ <b>support:</b>\n\n"
            f"<blockquote>{html.escape(reply)}</blockquote>"
        )
        lang = await deps._get_user_lang(user_id)
        await deps.MessageManager.send_or_edit(
            message.bot,
            user_id,
            reply_text,
            parse_mode="HTML",
            reply_markup=deps.close_ticket_kb(lang),
            banner_name="support",
        )
        try:
            await deps.Database.append_ticket_message(ticket["id"], user_id, "support", reply)
        except Exception as exc:
            deps.logger.warning("[SUPPORT] Ответ тикета %s не удалось сохранить: %s", ticket["id"], exc)
        try:
            await message.react([{"type": "emoji", "emoji": "👍"}])
        except Exception as exc:
            deps.logger.warning("[SUPPORT] Не удалось поставить реакцию: %s", exc)
        deps.logger.info("[SUPPORT] Ответ админа переслан пользователю %s", user_id)
    except Exception as exc:
        deps.logger.error("[SUPPORT] Ошибка обработки ответа админа: %s", exc)
