"""Hold strong references to fire-and-forget asyncio tasks."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def spawn_background_task(
    coro: Coroutine[Any, Any, Any],
    *,
    name: str | None = None,
    logger: logging.Logger | None = None,
) -> asyncio.Task[Any]:
    """Schedule a coroutine while keeping a strong reference until completion."""
    task = asyncio.create_task(coro, name=name) if name else asyncio.create_task(coro)
    if hasattr(task, "add_done_callback"):
        _BACKGROUND_TASKS.add(task)

        def _on_done(done_task: asyncio.Task[Any]) -> None:
            _BACKGROUND_TASKS.discard(done_task)
            if done_task.cancelled():
                return
            try:
                exc = done_task.exception()
            except Exception:
                return
            if exc is not None and logger is not None:
                logger.error(
                    "[BG TASK] %s failed: %s",
                    name or "task",
                    exc,
                    exc_info=exc,
                )

        task.add_done_callback(_on_done)
    return task
