# -*- coding: utf-8 -*-
"""Глобальный обработчик ошибок для Telegram-бота.

Перехватывает все необработанные исключения и логирует их,
предотвращая падение бота.
"""

import logging
from typing import Any, Callable, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)


class GlobalErrorHandler(BaseMiddleware):
    """Глобальный обработчик ошибок для всех хендлеров."""

    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        """Перехватывает ошибки в хендлерах."""
        try:
            return await handler(event, data)
        except Exception as e:
            from_user = getattr(event, "from_user", None)
            # Логируем ошибку с полным стектрейсом
            logger.critical(
                f"Global error handler caught exception: {e}",
                exc_info=True,
                extra={
                    "user_id": getattr(from_user, "id", None),
                    "event_type": type(event).__name__,
                }
            )
            
            # Пытаемся уведомить пользователя (если возможно)
            try:
                if isinstance(event, Message):
                    await MessageManager.send_or_edit(
                        event.bot,
                        event.chat.id,
                        "⚠️ произошла непредвиденная ошибка.\n"
                        "попробуйте позже или обратитесь в поддержку.",
                        banner_name="support",
                    )
                elif isinstance(event, CallbackQuery):
                    await event.answer(
                        "⚠️ произошла ошибка. попробуйте снова.",
                        show_alert=True
                    )
            except Exception as notification_error:
                logger.error(f"Failed to notify user about error: {notification_error}")
            
            # Не пробрасываем ошибку дальше — предотвращаем краш бота
            return None


async def register_global_error_handler(dp):
    """Регистрирует глобальный обработчик ошибок в диспетчер."""
    # Регистрируем middleware на все типы событий
    dp.message.middleware(GlobalErrorHandler())
    dp.callback_query.middleware(GlobalErrorHandler())
    logger.info("Global error handler registered")
