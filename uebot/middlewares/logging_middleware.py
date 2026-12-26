# -*- coding: utf-8 -*-
"""Middleware для логирования действий пользователей в БД."""

import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery

from database import Database
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)


def _message_audit_payload(event: Message) -> str:
    """Describe an inbound message without retaining user-provided content."""
    if event.text is not None:
        return f"[text length={len(event.text)}]"
    if event.caption is not None:
        return f"[caption length={len(event.caption)}]"
    return "[media]"


def _callback_audit_payload(data: str | None) -> str:
    """Record what the user clicked without persisting callback identifiers."""
    value = str(data or "")
    labels = {
        "onboarding_check": "подтвердил ознакомление",
        "onboarding_skip": "пропустил ознакомление",
        "forget_me_confirm": "подтвердил удаление профиля",
        "forget_me_cancel": "отменил удаление профиля",
        "menu_subscription": "открыл подписку",
        "menu_referral": "открыл реферальную программу",
        "menu_keys": "открыл ключи",
        "menu_promo": "открыл промокод",
        "menu_help": "открыл помощь",
        "menu_language": "открыл выбор языка",
        "menu_support": "открыл поддержку",
        "menu_ticket": "создал обращение в поддержку",
        "custom_confirm": "подтвердил индивидуальный тариф",
        "custom_noop": "просмотрел параметры тарифа",
        "keys_generate": "запросил создание ключей",
        "keys_manage_hysteria": "открыл управление Hysteria",
        "keys_manage_awg": "открыл управление AmneziaWG",
        "keys_who_connected": "открыл подключённые устройства",
        "keys_reset": "подтвердил сброс ключей",
        "keys_reset_confirm": "открыл подтверждение сброса ключей",
        "keys_reset_hysteria": "выбрал сброс Hysteria-ключа",
        "keys_reset_awg": "выбрал сброс AmneziaWG-ключа",
        "instruction_hysteria": "открыл инструкцию Hysteria",
        "instruction_awg": "открыл инструкцию AmneziaWG",
        "support_yes": "подтвердил обращение в поддержку",
        "support_send_survey": "отправил опрос поддержки",
        "back_support_confirm": "вернулся к подтверждению обращения",
        "ticket_send": "отправил обращение в поддержку",
        "ticket_close": "закрыл обращение в поддержку",
        "back_main": "вернулся в главное меню",
    }
    if value in labels:
        return f"кнопка: {labels[value]}"
    prefixes = (
        ("buy_", "выбрал тариф"),
        ("pay_stars_", "выбрал оплату Stars"),
        ("pay_cards_", "выбрал оплату картой"),
        ("custom_adjust_", "изменил параметры тарифа"),
        ("keys_manage_", "открыл управление протоколом"),
        ("help_", "открыл раздел помощи"),
        ("ticket_", "перешёл по шагу обращения"),
        ("survey_", "ответил в опросе поддержки"),
        ("lang_", "выбрал язык"),
        ("back_", "вернулся назад"),
    )
    for prefix, label in prefixes:
        if value.startswith(prefix):
            return f"кнопка: {label}"
    return "кнопка: действие в боте"


class LoggingMiddleware(BaseMiddleware):
    """Логирует каждое сообщение и callback_query в таблицу user_actions."""
    
    async def __call__(
        self,
        handler: Callable[[Any, Dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: Dict[str, Any]
    ) -> Any:
        try:
            if isinstance(event, Message):
                tg_id = event.from_user.id if event.from_user else None
                if tg_id:
                    action_type = "message"
                    await Database.log_action(
                        tg_id, action_type, _message_audit_payload(event)
                    )
            
            elif isinstance(event, CallbackQuery):
                # Callback содержит фактическое сообщение из Telegram. Это
                # позволяет редактировать photo caption уже на первом клике
                # после рестарта процесса, не пересылая баннер заново.
                message = event.message
                if message is not None:
                    if getattr(message, "photo", None):
                        message_kind = "photo"
                    elif getattr(message, "document", None):
                        message_kind = "document"
                    else:
                        message_kind = "text"
                    MessageManager.remember_message(
                        message.chat.id, message.message_id, message_kind,
                    )

                tg_id = event.from_user.id if event.from_user else None
                if tg_id:
                    action_type = "callback"
                    await Database.log_action(
                        tg_id, action_type, _callback_audit_payload(event.data)
                    )
        except Exception as e:
            logger.debug(f"[LOG MW] Ошибка логирования: {e}")

        try:
            tg_id = event.from_user.id if getattr(event, "from_user", None) else None
            if tg_id:
                from config import ADMIN_TG_ID
                from locales import t

                is_start_cmd = isinstance(event, Message) and bool(
                    (event.text or "").strip().startswith("/start")
                )
                if tg_id != ADMIN_TG_ID and not is_start_cmd and await Database.is_blocked(tg_id):
                    user = await Database.get_user(tg_id)
                    lang = user.get("lang", "ru") if user else "ru"
                    if isinstance(event, CallbackQuery):
                        await event.answer(t(lang, "auth_blocked"), show_alert=True)
                    elif isinstance(event, Message):
                        await event.answer(t(lang, "auth_blocked"))
                    return None
        except Exception as e:
            logger.error(f"[LOG MW] Ошибка проверки блокировки (fail-closed): {e}")
            return None

        return await handler(event, data)

