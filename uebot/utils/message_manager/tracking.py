"""Трекинг последнего сообщения: single-window state и его persistence.

Vyvozheno iz utils.message_manager (ответственность за окно сообщения).
"""

import asyncio
import logging
import weakref
from typing import Dict, Optional

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger("utils.message_manager.tracking")


class TrackingMixin:
    """Хранилище ID последнего сообщения и его типовых сопутствующих полей."""

    # Хранилище последних сообщений: {chat_id: message_id}
    _last_messages: Dict[int, int] = {}
    # Тип нужен, чтобы безопасно выбрать editMessageCaption или editMessageText.
    _last_message_kinds: Dict[int, str] = {}
    _last_banner_names: Dict[int, str] = {}
    _last_banner_themes: Dict[int, str] = {}
    # Для текста длиннее лимита Telegram баннер отправляется отдельным
    # соседним сообщением и удаляется вместе с основным окном.
    _companion_banner_ids: Dict[int, int] = {}
    # Версия последнего запрошенного экрана. Быстрые последовательные клики
    # не должны заставлять пользователя ждать прорисовки устаревших экранов.
    _render_versions: Dict[int, int] = {}

    # Сериализуем операции внутри одного чата: два быстрых callback не должны
    # оставить два "последних" сообщения. WeakValueDictionary не накапливает
    # lock-объекты после завершения запросов от давно ушедших пользователей.
    _chat_locks: weakref.WeakValueDictionary = weakref.WeakValueDictionary()

    @classmethod
    def _get_chat_lock(cls, chat_id: int) -> asyncio.Lock:
        lock = cls._chat_locks.get(chat_id)
        if lock is None:
            lock = asyncio.Lock()
            cls._chat_locks[chat_id] = lock
        return lock

    @classmethod
    def remember_message(
        cls, chat_id: int, message_id: int, message_kind: str,
    ) -> None:
        """Запоминает фактический тип окна из входящего callback query."""
        cls._last_messages[chat_id] = message_id
        cls._last_message_kinds[chat_id] = message_kind

    @classmethod
    async def _delete_tracked_message(cls, bot: Bot, chat_id: int):
        """Удаляет последнее отслеживаемое сообщение пользователя."""
        msg_id = cls._last_messages.pop(chat_id, None)
        cls._last_message_kinds.pop(chat_id, None)
        cls._last_banner_names.pop(chat_id, None)
        cls._last_banner_themes.pop(chat_id, None)
        companion_id = cls._companion_banner_ids.pop(chat_id, None)
        if msg_id is None:
            try:
                from database import Database

                if Database._pool is not None:
                    msg_id = await Database.get_last_bot_message_id(chat_id)
            except Exception as error:
                logger.warning("[MSG] Не удалось прочитать сохранённое сообщение: %s", error)
        if msg_id:
            try:
                await bot.delete_message(chat_id=chat_id, message_id=msg_id)
            except TelegramAPIError:
                pass
        if companion_id and companion_id != msg_id:
            try:
                await bot.delete_message(chat_id=chat_id, message_id=companion_id)
            except TelegramAPIError:
                pass
        try:
            from database import Database

            if Database._pool is not None:
                await Database.set_last_bot_message_id(chat_id, None)
        except Exception as error:
            logger.warning("[MSG] Не удалось очистить сохранённое сообщение: %s", error)

    @classmethod
    async def _get_tracked_message_id(cls, chat_id: int) -> Optional[int]:
        """Возвращает текущее окно из памяти или persistent tracking."""
        msg_id = cls._last_messages.get(chat_id)
        if msg_id is not None:
            return msg_id
        try:
            from database import Database

            if Database._pool is not None:
                return await Database.get_last_bot_message_id(chat_id)
        except Exception as error:
            logger.warning("[MSG] Не удалось прочитать сохранённое сообщение: %s", error)
        return None

    @classmethod
    async def _track_message(
        cls, chat_id: int, message_id: int, message_kind: str,
    ) -> None:
        cls._last_messages[chat_id] = message_id
        cls._last_message_kinds[chat_id] = message_kind
        try:
            from database import Database

            if Database._pool is not None:
                await Database.set_last_bot_message_id(chat_id, message_id)
        except Exception as error:
            logger.warning("[MSG] Не удалось сохранить message_id: %s", error)
