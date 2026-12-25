# -*- coding: utf-8 -*-
"""Обязательная проверка подписки на Telegram-канал."""

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards import required_channel_kb
from locales import t
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)

ACTIVE_MEMBER_STATUSES = {"member", "administrator", "creator", "owner"}
CHANNEL_ADMIN_STATUSES = {"administrator", "creator", "owner"}
REQUIRED_CHANNEL_CHECK_CALLBACK = "required_channel_check"


def is_active_channel_member(member: Any) -> bool:
    """Возвращает True только для пользователей, которые остаются в канале."""
    status = getattr(member, "status", "")
    status = getattr(status, "value", status)
    if status in ACTIVE_MEMBER_STATUSES:
        return True
    return status == "restricted" and bool(getattr(member, "is_member", False))


async def verify_bot_channel_admin(bot: Bot, channel_id: int | str) -> None:
    """Проверяет право бота надёжно запрашивать участников канала."""
    try:
        bot_user = await bot.get_me()
        member = await bot.get_chat_member(channel_id, bot_user.id)
    except Exception as error:
        raise RuntimeError(
            "бот не может открыть обязательный Telegram-канал"
        ) from error

    status = getattr(member, "status", "")
    status = getattr(status, "value", status)
    if status not in CHANNEL_ADMIN_STATUSES:
        raise RuntimeError(
            "бот должен быть администратором обязательного Telegram-канала"
        )


def validate_required_channel_config(channel_id: int | str, channel_url: str) -> None:
    """Не допускает запуск бота без настроенного обязательного канала."""
    if not str(channel_id or "").strip():
        raise RuntimeError("REQUIRED_CHANNEL_ID не настроен")
    if not str(channel_url or "").strip():
        raise RuntimeError("REQUIRED_CHANNEL_URL не настроен")


async def ensure_required_channel_member(
    bot: Bot,
    user_id: int,
    chat_id: int,
    lang: str,
    *,
    channel_id: int | str,
    channel_url: str,
    refresh_requested: bool = False,
    callback_id: str | None = None,
) -> bool:
    """Проверяет подписку (с кэшем в БД) и показывает gate, если юзер не в канале."""
    async def _show_gate(alert_key: str) -> None:
        await MessageManager.send_or_edit(
            bot,
            chat_id,
            t(lang, "required_channel_text"),
            reply_markup=required_channel_kb(channel_url, lang),
            parse_mode="HTML",
            banner_name="menu",
        )
        if callback_id:
            await bot.answer_callback_query(
                callback_id,
                t(lang, alert_key),
                show_alert=True,
            )

    try:
        saved_membership = await Database.get_channel_membership_check(user_id)
    except Exception as error:
        logger.warning(
            "Не удалось прочитать проверку канала для пользователя %s: %s",
            user_id,
            type(error).__name__,
        )
        await _show_gate("required_channel_check_error")
        return False

    if saved_membership is True:
        return True
    if saved_membership is False and not refresh_requested:
        await _show_gate("required_channel_not_subscribed")
        return False

    try:
        member = await bot.get_chat_member(channel_id, user_id)
    except Exception as error:
        logger.warning(
            "Telegram не проверил подписку пользователя %s: %s",
            user_id,
            type(error).__name__,
        )
        await _show_gate("required_channel_check_error")
        return False

    is_member = is_active_channel_member(member)
    try:
        await Database.set_channel_membership_check(user_id, is_member)
    except Exception as error:
        logger.warning(
            "Не удалось сохранить проверку канала для пользователя %s: %s",
            user_id,
            type(error).__name__,
        )
        await _show_gate("required_channel_check_error")
        return False

    if is_member:
        return True

    await _show_gate("required_channel_not_subscribed")
    return False


class RequiredChannelMiddleware(BaseMiddleware):
    """Закрывает все приватные действия бота для неподписанных пользователей."""

    def __init__(self, bot: Bot, channel_id: int | str, channel_url: str) -> None:
        self.bot = bot
        self.channel_id = channel_id
        self.channel_url = channel_url

    @staticmethod
    def _private_context(event: Any) -> tuple[int, int, str | None] | None:
        if isinstance(event, Message):
            chat = event.chat
            callback_id = None
        elif isinstance(event, CallbackQuery):
            chat = getattr(event.message, "chat", None)
            callback_id = event.id
        else:
            return None

        user = getattr(event, "from_user", None)
        raw_chat_type = getattr(chat, "type", None)
        chat_type = getattr(raw_chat_type, "value", raw_chat_type)
        if user is None or chat is None or chat_type != "private":
            return None
        return user.id, chat.id, callback_id

    async def _language(self, user_id: int) -> str:
        try:
            user = await Database.get_user(user_id)
        except Exception as error:
            logger.warning(
                "Не удалось определить язык при проверке канала: %s",
                type(error).__name__,
            )
            return "ru"
        return (user or {}).get("lang", "ru")

    async def _show_gate(
        self,
        chat_id: int,
        lang: str,
        callback_id: str | None,
        alert_key: str,
    ) -> None:
        await MessageManager.send_or_edit(
            self.bot,
            chat_id,
            t(lang, "required_channel_text"),
            reply_markup=required_channel_kb(self.channel_url, lang),
            parse_mode="HTML",
            banner_name="menu",
        )
        if callback_id:
            await self.bot.answer_callback_query(
                callback_id,
                t(lang, alert_key),
                show_alert=True,
            )

    @staticmethod
    def _is_explicit_membership_refresh(event: Any) -> bool:
        return (
            isinstance(event, CallbackQuery)
            and getattr(event, "data", None) == REQUIRED_CHANNEL_CHECK_CALLBACK
        )

    @staticmethod
    def _is_start_command(event: Any) -> bool:
        """Пропускает /start до auth, чтобы не потерять deep-link реферала."""
        if not isinstance(event, Message):
            return False
        text = (getattr(event, "text", None) or "").strip()
        if not text:
            return False
        return text.split(maxsplit=1)[0].split("@", 1)[0] == "/start"

    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        context = self._private_context(event)
        if context is None:
            return await handler(event, data)
        if self._is_start_command(event):
            return await handler(event, data)

        user_id, chat_id, callback_id = context
        lang = await self._language(user_id)
        refresh_requested = self._is_explicit_membership_refresh(event)
        is_member = await ensure_required_channel_member(
            self.bot,
            user_id,
            chat_id,
            lang,
            channel_id=self.channel_id,
            channel_url=self.channel_url,
            refresh_requested=refresh_requested,
            callback_id=callback_id,
        )
        if is_member:
            return await handler(event, data)
        return None


def register_required_channel_middleware(
    dp: Any,
    bot: Bot,
    channel_id: int | str,
    channel_url: str,
) -> RequiredChannelMiddleware:
    """Ставит проверку до фильтров и обработчиков всех личных действий."""
    validate_required_channel_config(channel_id, channel_url)
    middleware = RequiredChannelMiddleware(bot, channel_id, channel_url)
    dp.message.outer_middleware(middleware)
    dp.callback_query.outer_middleware(middleware)
    return middleware
