"""Опрос перед обращением в поддержку и создание support-тикета."""

import html


VALID_SURVEY_OS_TOKENS = {"android", "ios", "windows", "macos", "linux"}
VALID_SURVEY_PROTO_TOKENS = {"hysteria", "awg31", "awg", "unknown"}
VALID_SURVEY_SYMPTOM_TOKENS = {
    "no_connect", "no_traffic", "slow", "disconnects", "import_error", "other",
}
VALID_SURVEY_ANSWER_VALUES = (
    {"yes", "no", "all", "specific", "standard"}
    | VALID_SURVEY_OS_TOKENS
    | VALID_SURVEY_PROTO_TOKENS
    | VALID_SURVEY_SYMPTOM_TOKENS
)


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


def get_survey_questions(protocol: str, *, hysteria, awg) -> list:
    return hysteria if protocol == "hysteria" else awg


async def show_survey_question(bot, chat_id: int, lang: str, question: tuple, *, deps):
    question_key, text_key, question_type = question
    if question_type == "obfs":
        keyboard = deps.survey_obfs_type_kb(question_key, lang)
    elif question_type == "server_choice":
        keyboard = deps.survey_server_choice_kb(question_key, lang)
    else:
        keyboard = deps.survey_yes_no_kb(question_key, lang)
    await deps.MessageManager.send_or_edit(
        bot, chat_id, deps.t(lang, text_key), reply_markup=keyboard,
        banner_name="support",
    )


def format_answer(lang: str, question_key: str, value: str, *, translate) -> str:
    mapping = {
        "yes": translate(lang, "answer_yes"),
        "no": translate(lang, "answer_no"),
        "all": translate(lang, "answer_all_servers"),
        "specific": translate(lang, "answer_specific_server"),
        "standard": translate(lang, "obfs_standard"),
    }
    return mapping.get(value, html.escape(str(value)))


def readable_question_name(lang: str, question_key: str, *, translate) -> str:
    names = {
        "obfs_type": translate(lang, "survey_q_obfs_type"),
        "server_used": translate(lang, "survey_q_server_used"),
        "app_version": translate(lang, "survey_q_app_version"),
    }
    return names.get(question_key, html.escape(str(question_key)))


def _summary(lang, questions, answers, *, deps):
    return "\n".join(
        f"• {html.escape(str(deps._readable_q_name(lang, key)))}: "
        f"{html.escape(str(deps._format_answer(lang, key, answers.get(key, '—'))))}"
        for key, _text_key, _question_type in questions
    )


async def start_support_flow(callback, *, deps):
    tg_id = callback.from_user.id
    lang = await deps._get_user_lang(tg_id)
    ticket = await deps.Database.get_open_ticket(tg_id)
    if ticket:
        raw_text = (ticket.get("message_text", "") or "без описания")[:60]
        ticket_info = html.escape(f"#{ticket['id']}: {raw_text}")
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "support_active_ticket_info", ticket_info=ticket_info),
            reply_markup=deps.support_waiting_kb(lang),
            parse_mode="HTML",
            banner_name="support",
        )
        return
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "support_confirm_title"),
        reply_markup=deps.support_confirm_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


async def support_confirmed(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    await state.set_state(deps.SupportStates.survey)
    await state.update_data(survey_step=0, survey_answers={}, survey_protocol=None)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "survey_q_protocol_choice"),
        reply_markup=deps.survey_protocol_choice_kb(lang),
        banner_name="support",
    )


async def survey_proto_choice(callback, state, *, deps):
    await callback.answer()
    raw_proto = callback.data.removeprefix("survey_proto_")
    if raw_proto not in VALID_SURVEY_PROTO_TOKENS:
        return
    protocol = "hysteria" if raw_proto == "hysteria" else "awg"
    lang = await deps._get_user_lang(callback.from_user.id)
    questions = deps._get_survey_questions(protocol)
    await state.update_data(survey_protocol=protocol, survey_step=0, survey_answers={})
    await deps._show_survey_question(
        callback.bot, callback.message.chat.id, lang, questions[0]
    )


async def survey_back_step(callback, state, *, deps):
    await callback.answer()
    data = await state.get_data()
    step = data.get("survey_step", 0)
    protocol = data.get("survey_protocol", "awg")
    lang = await deps._get_user_lang(callback.from_user.id)
    if step <= 0:
        await state.update_data(survey_step=0, survey_answers={}, survey_protocol=None)
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            deps.t(lang, "survey_q_protocol_choice"),
            reply_markup=deps.survey_protocol_choice_kb(lang),
            banner_name="support",
        )
        return
    previous_step = step - 1
    await state.update_data(survey_step=previous_step)
    await deps._show_survey_question(
        callback.bot,
        callback.message.chat.id,
        lang,
        deps._get_survey_questions(protocol)[previous_step],
    )


async def survey_back_to_start(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    await state.update_data(survey_step=0, survey_answers={}, survey_protocol=None)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "survey_q_protocol_choice"),
        reply_markup=deps.survey_protocol_choice_kb(lang),
        banner_name="support",
    )


async def process_survey_answer(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    data = await state.get_data()
    step = data.get("survey_step", 0)
    answers = data.get("survey_answers", {})
    questions = deps._get_survey_questions(data.get("survey_protocol", "awg"))
    valid_keys = {q[0] for q in questions} | {"os", "proto", "symptom"}
    parts = callback.data.replace("survey_", "").rsplit("_", 1)
    if len(parts) != 2 or parts[0] not in valid_keys or parts[1] not in VALID_SURVEY_ANSWER_VALUES:
        return
    answers[parts[0]] = parts[1]
    next_step = step + 1
    if next_step >= len(questions):
        await state.update_data(survey_answers=answers)
        text = (
            f"{deps.t(lang, 'survey_confirm_title')}\n\n"
            f"{_summary(lang, questions, answers, deps=deps)}"
        )
        await deps.MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            text,
            reply_markup=deps.survey_confirm_kb(lang),
            parse_mode="HTML",
            banner_name="support",
        )
        return
    await state.update_data(survey_step=next_step, survey_answers=answers)
    await deps._show_survey_question(
        callback.bot, callback.message.chat.id, lang, questions[next_step]
    )


async def support_request_description(callback, state, *, deps):
    await callback.answer()
    lang = await deps._get_user_lang(callback.from_user.id)
    await state.set_state(deps.SupportStates.waiting_for_support_description)
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        deps.t(lang, "support_description_prompt"),
        parse_mode="HTML",
        banner_name="support",
    )


async def process_support_description(message, state, *, deps):
    description = message.text or ""
    lang = await deps._get_user_lang(message.from_user.id)
    if len(description.strip()) < deps.MIN_SUPPORT_DESC_LENGTH:
        await message.bot.send_message(
            message.chat.id, deps.t(lang, "support_description_too_short")
        )
        return
    try:
        await message.delete()
    except Exception:
        pass
    await state.update_data(support_description=description)
    data = await state.get_data()
    protocol = data.get("survey_protocol", "unknown")
    protocol_name = html.escape(
        str({"hysteria": "happ", "awg": "amneziawg"}.get(protocol, protocol))
    )
    questions = deps._get_survey_questions(protocol)
    summary = _summary(lang, questions, data.get("survey_answers", {}), deps=deps)
    text = (
        f"{deps.t(lang, 'survey_confirm_title')}\n\n"
        f"📡 протокол: {protocol_name}\n\n📋 ответы:\n{summary}\n\n"
        f"✏️ описание:\n{html.escape(description)}"
    )
    await deps.MessageManager.send_or_edit(
        message.bot,
        message.chat.id,
        text,
        reply_markup=deps.survey_confirm_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


async def send_support_survey(callback, state, *, deps):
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
    answers = data.get("survey_answers", {})
    protocol = data.get("survey_protocol", "unknown")
    description = data.get("support_description", "")
    protocol_name = html.escape(
        str({"hysteria": "happ", "awg": "amneziawg"}.get(protocol, protocol))
    )
    safe_username = html.escape(str(username))
    lines = [
        f"🛠️ <b>[техподдержка] @{safe_username} | id: {tg_id}</b>",
        "",
        f"📡 протокол: {protocol_name}",
        "",
        "📋 ответы на опросник:",
    ]
    for key, value in answers.items():
        safe_q = html.escape(str(deps._readable_q_name(lang, key)))
        safe_a = html.escape(str(deps._format_answer(lang, key, value)))
        lines.append(f"• {safe_q}: {safe_a}")
    if description:
        lines.extend(("", f"✏️ описание проблемы:\n{html.escape(description)}"))
    lines.extend(("", "⏳ пользователь ожидает ответа"))
    try:
        await callback.bot.send_message(
            deps.SUPPORT_GROUP_ID, "\n".join(lines), parse_mode="HTML"
        )
    except Exception as exc:
        deps.logger.error("[SUPPORT] Ошибка отправки в группу: %s", exc)
    ticket_text = f"техподдержка: {protocol_name}"
    if description:
        ticket_text += f" | {description[:100]}"
    await deps.Database.create_ticket(tg_id, ticket_text, answers)
    await state.clear()
    waiting_text = (
        f"{deps.t(lang, 'support_waiting_title')}\n\n"
        f"{deps.t(lang, 'support_waiting_text')}"
    )
    await deps.MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        waiting_text,
        reply_markup=deps.support_waiting_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


async def back_to_support_confirm(callback, state, *, deps):
    await callback.answer()
    await state.clear()
    await deps.start_support_flow(callback)
