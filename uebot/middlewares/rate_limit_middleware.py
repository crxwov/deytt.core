# -*- coding: utf-8 -*-
"""Rate limiting middleware для защиты от спама."""

import time
import logging
from collections import defaultdict, deque

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)


class RateLimitMiddleware(BaseMiddleware):
    """Простой in-memory rate limiter по user_id."""

    def __init__(self, max_per_minute: int = 60):
        self.max_per_minute = max_per_minute
        self._requests: dict[int, deque[float]] = defaultdict(deque)
        self._checks = 0

    def _cleanup_stale_users(self, window_start: float) -> None:
        stale_users = [
            user_id for user_id, requests in self._requests.items()
            if not requests or requests[-1] <= window_start
        ]
        for user_id in stale_users:
            self._requests.pop(user_id, None)

    def _is_allowed(self, user_id: int) -> bool:
        now = time.time()
        window_start = now - 60

        self._checks += 1
        if self._checks % 256 == 0:
            self._cleanup_stale_users(window_start)

        requests = self._requests[user_id]
        while requests and requests[0] <= window_start:
            requests.popleft()

        if len(requests) >= self.max_per_minute:
            return False

        requests.append(now)
        return True

    async def __call__(self, handler, event, data):
        user_id = None
        if isinstance(event, Message):
            user_id = event.from_user.id if event.from_user else None
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id if event.from_user else None

        if user_id and not self._is_allowed(user_id):
            logger.warning(f"[RATE_LIMIT] Превышен лимит для пользователя {user_id}")
            if isinstance(event, CallbackQuery):
                await event.answer("⏳ слишком много запросов, подождите минуту", show_alert=True)
            elif isinstance(event, Message):
                await MessageManager.send_or_edit(
                    event.bot,
                    event.chat.id,
                    "⏳ слишком много запросов, подождите минуту",
                    banner_name="menu",
                )
            return

        return await handler(event, data)
