"""Фоновый цикл сбора статистики узлов и контроля квот планов."""

from __future__ import annotations

import asyncio
import logging

from app.config import settings

from .metrics import collect_enabled_nodes_stats
from .plans import enforce_plans

logger = logging.getLogger(__name__)

# ── фоновый сбор статистики ──────────────────────────────────────────────────

_monitor_task: asyncio.Task | None = None


async def _monitor_loop(db) -> None:
    interval = settings.mtproxy_stats_interval
    while True:
        await asyncio.sleep(interval)
        try:
            await collect_enabled_nodes_stats(db)
            # После накопления трафика — общая квота планов (отзыв перерасхода).
            await enforce_plans(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("[MTPROXY] stats monitor iteration failed")


async def start_monitor(db) -> None:
    global _monitor_task
    if _monitor_task is None or _monitor_task.done():
        _monitor_task = asyncio.create_task(_monitor_loop(db))
        logger.info("[MTPROXY] stats monitor started (interval=%ss)", settings.mtproxy_stats_interval)


async def stop_monitor() -> None:
    global _monitor_task
    if _monitor_task and not _monitor_task.done():
        _monitor_task.cancel()
        try:
            await _monitor_task
        except asyncio.CancelledError:
            pass
    _monitor_task = None
