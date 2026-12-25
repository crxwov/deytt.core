"""Создание, предпросмотр, отправка и закрытие тикетов."""

import html


VALID_TICKET_CATEGORIES = {"key_not_work", "bug_report", "other"}
VALID_TICKET_PROTOCOLS = {"hysteria", "awg", "awg31"}


async def _has_open_ticket(tg_id: int, *, deps) -> bool:
    db_cls = getattr(deps, "Database", None)
    if db_cls is None:
        return False
    pool_connected = getattr(db_cls, "_pool", None) is not None
    count_fn = getattr(db_cls, "count_open_tickets", None)
    if count_fn is not None and (
        pool_connected or getattr(count_fn, "__self__", None) is not db_cls
    ):
        open_count = await count_fn(tg_id)
        if isinstance(open_count, int) and not isinstance(open_count, bool) and open_count > 0:
            return True
    get_fn = getattr(db_cls, "get_open_ticket", None)
    if get_fn is not None and (
        pool_connected or getattr(get_fn, "__self__", None) is not db_cls
    ):
        ticket = await get_fn(tg_id)
        if isinstance(ticket, dict) and ticket:
            return True
    return False


async def start_ticket_flow(callback, *, deps):
    lang = await deps._get_user_lang(callback.from_user.id)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "ticket_category_title"),
        reply_markup=deps.ticket_category_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


async def ticket_select_category(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    category = callback.data.replace("ticket_cat_", "")
    if category not in VALID_TICKET_CATEGORIES:
        return
    if category == "key_not_work":
        await state.update_data(ticket_category=category)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "ticket_protocol_title"),
            reply_markup=deps.ticket_protocol_kb(lang),
            parse_mode="HTML",
            banner_name="support",
        )
        return
    if category == "bug_report":
        await state.update_data(ticket_category=category, ticket_protocol=None)
        await state.set_state(deps.SupportStates.waiting_for_ticket_details)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            f"🐛 <b>{deps.t(lang, 'ticket_cat_bug_report')}</b>\n\n"
            f"опишите проблему подробно (минимум {deps.MIN_TICKET_LENGTH} символов):",
            parse_mode="HTML",
            banner_name="support",
        )
        return
    category_name = deps.t(lang, "ticket_cat_other") if category == "other" else html.escape(str(category))
    await state.update_data(
        ticket_category=category, ticket_protocol=None, ticket_details=""
    )
    text = (
        f"{deps.t(lang, 'ticket_preview_title')}\n\n"
        f"{deps.t(lang, 'ticket_preview_text', category=category_name)}"
    )
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=deps.ticket_preview_kb(lang, has_details=False),
        parse_mode="HTML",
        banner_name="support",
    )


async def ticket_select_protocol(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    protocol = callback.data.replace("ticket_proto_", "")
    if protocol not in VALID_TICKET_PROTOCOLS:
        return
    protocol_name = {"hysteria": "happ", "awg": "amneziawg", "awg31": "amneziawg 2.0"}.get(
        protocol, html.escape(str(protocol))
    )
    await state.update_data(ticket_category="key_not_work", ticket_protocol=protocol)
    await state.set_state(deps.SupportStates.waiting_for_ticket_details)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        f"🔑 <b>не работает {protocol_name}</b>\n\n"
        f"опишите проблему подробно (минимум {deps.MIN_TICKET_LENGTH} символов):",
        parse_mode="HTML",
        banner_name="support",
    )


async def ticket_add_details(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    await state.set_state(deps.SupportStates.waiting_for_ticket_details)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "ticket_add_details_prompt"),
        parse_mode="HTML",
        banner_name="support",
    )


def _category_name(lang, category, protocol, *, deps):
    names = {
        "bug_report": deps.t(lang, "ticket_cat_bug_report"),
        "key_not_work": deps.t(lang, "ticket_cat_key_not_work"),
        "other": deps.t(lang, "ticket_cat_other"),
    }
    name = names.get(category, html.escape(str(category)))
    if protocol:
        protocol_name = {"hysteria": "happ", "awg": "amneziawg", "awg31": "amneziawg 2.0"}.get(
            protocol, html.escape(str(protocol))
        )
        name += f" — {protocol_name}"
    return name


async def process_ticket_details(message, state, *, deps):
    details = message.text or ""
    if len(details.strip()) < deps.MIN_TICKET_LENGTH:
        lang = await deps._get_user_lang(message.from_user.id)
        await deps.MessageManager.send_or_edit(
            message.bot,
            message.chat.id,
            f"⚠️ пожалуйста, опишите проблему подробнее (минимум {deps.MIN_TICKET_LENGTH} символов)",
            banner_name="support",
        )
        return
    await state.update_data(ticket_details=details)
    try:
        await message.delete()
    except Exception:
        pass
    lang = await deps._get_user_lang(message.from_user.id)
    data = await state.get_data()
    category_name = _category_name(
        lang,
        data.get("ticket_category", "other"),
        data.get("ticket_protocol"),
        deps=deps,
    )
    text = (
        "📋 <b>предпросмотр тикета</b>\n\n"
        f"категория: {category_name}\nописание:\n{html.escape(details)}\n\n"
        "проверьте данные перед отправкой"
    )
    await deps.MessageManager.send_or_edit(
        message.bot,
        message.chat.id,
        text,
        reply_markup=deps.ticket_preview_kb(lang, has_details=True),
        parse_mode="HTML",
        banner_name="support",
    )


async def ticket_edit_details(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    data = await state.get_data()
    category = data.get("ticket_category", "other")
    protocol = data.get("ticket_protocol")
    label = {
        "bug_report": "🐛 баг репорт",
        "key_not_work": "🔑 не работает ключ",
        "other": "💬 другое",
    }.get(category, html.escape(str(category)))
    if protocol:
        proto_label = {"hysteria": "happ", "awg": "amneziawg", "awg31": "amneziawg 2.0"}.get(
            protocol, html.escape(str(protocol))
        )
        label += f" ({proto_label})"
    await state.set_state(deps.SupportStates.waiting_for_ticket_details)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        f"{label}\n\nопишите проблему подробно (минимум {deps.MIN_TICKET_LENGTH} символов):",
        parse_mode="HTML",
        banner_name="support",
    )


async def send_ticket(callback, state, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    username = callback.from_user.username or "user"
    lang = await deps._get_user_lang(tg_id)
    if await _has_open_ticket(tg_id, deps=deps):
        await state.clear()
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "support_ticket_exists"),
            reply_markup=deps.support_waiting_kb(lang),
            parse_mode="HTML",
            banner_name="support",
        )
        return
    data = await state.get_data()
    category = data.get("ticket_category", "other")
    protocol = data.get("ticket_protocol")
    details = data.get("ticket_details", "")
    if category in ("bug_report", "key_not_work") and len(details.strip()) < deps.MIN_TICKET_LENGTH:
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            f"⚠️ пожалуйста, опишите проблему подробнее (минимум {deps.MIN_TICKET_LENGTH} символов)",
            reply_markup=deps.ticket_preview_kb(lang),
            parse_mode="HTML",
            banner_name="support",
        )
        return
    category_label = {
        "bug_report": "🐛 баг репорт",
        "key_not_work": "🔑 не работает ключ",
        "other": "💬 другое",
    }.get(category, html.escape(str(category)))
    if protocol:
        proto_label = {"hysteria": "happ", "awg": "amneziawg", "awg31": "amneziawg 2.0"}.get(
            protocol, html.escape(str(protocol))
        )
        category_label += f" ({proto_label})"
    safe_username = html.escape(str(username))
    group_text = (
        f"🎫 <b>[тикет] @{safe_username} | id: {tg_id}</b>\n\n"
        f"📋 категория: {category_label}\n"
    )
    if details:
        group_text += f"📝 детали:\n{html.escape(details)}\n"
    actions = await deps.Database.get_recent_actions(tg_id, 5)
    if actions:
        actions_text = "\n".join(
            f"• {html.escape(str(action['action_type']))}: {html.escape(str(action.get('payload', ''))[:50])}"
            for action in actions
        )
        group_text += f"\n📊 последние действия:\n{actions_text}"
    try:
        await callback.bot.send_message(
            deps.SUPPORT_GROUP_ID, group_text, parse_mode="HTML"
        )
    except Exception as exc:
        deps.logger.error("[SUPPORT] Ошибка отправки тикета в группу: %s", exc)
    ticket_text = f"{category_label}: {details}" if details else category_label
    await deps.Database.create_ticket(tg_id, ticket_text)
    await state.clear()
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "ticket_sent_success"),
        reply_markup=deps.ticket_sent_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


async def back_to_ticket_category(callback, state, *, deps):
    await callback.answer()
    await state.clear()
    await deps.start_ticket_flow(callback)


async def close_ticket(callback, state, *, deps):
    await callback.answer()
    tg_id = callback.from_user.id
    username = callback.from_user.username or "user"
    lang = await deps._get_user_lang(tg_id)
    ticket = await deps.Database.get_open_ticket(tg_id)
    if ticket:
        await deps.Database.close_ticket(ticket["id"])
    try:
        await callback.bot.send_message(
            deps.SUPPORT_GROUP_ID,
            f"🔒 тикет от пользователя @{username} (id: {tg_id}) закрыт пользователем",
        )
    except Exception as exc:
        deps.logger.error("[SUPPORT] Ошибка уведомления о закрытии: %s", exc)
    await state.clear()
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "ticket_closed_success"),
        reply_markup=deps.new_ticket_after_close_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )
