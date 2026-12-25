"""Пересылка личных сообщений пользователя в существующий тикет."""

import html


async def forward_user_message_to_support(message, *, deps):
    if not message.text and not message.caption:
        return
    tg_id = message.from_user.id
    username = message.from_user.username or "user"
    ticket = await deps.Database.get_open_ticket(tg_id)
    if not ticket:
        return
    text = message.text or message.caption or ""
    group_text = (
        f"💬 <b>[тикет #{ticket['id']}] @{html.escape(username)} | id: {tg_id}</b>\n\n"
        f"{html.escape(text)}"
    )
    try:
        await message.bot.send_message(
            deps.SUPPORT_GROUP_ID, group_text, parse_mode="HTML"
        )
    except Exception as exc:
        deps.logger.error("[SUPPORT] Ошибка пересылки сообщения пользователя: %s", exc)
        return
    await deps.Database.log_action(tg_id, "support_user_message", str(ticket["id"]))
