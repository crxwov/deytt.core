# -*- coding: utf-8 -*-
"""Точка входа Telegram-бота deytt.vpn"""

import asyncio
import contextlib
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web
from config import (
    BANNER_PATHS,
    BANNER_THEME_PATHS,
    BOT_TOKEN,
    LOG_LEVEL,
    PLATEGA_CALLBACK_HOST,
    PLATEGA_CALLBACK_PORT,
    REQUIRED_CHANNEL_ID,
    REQUIRED_CHANNEL_URL,
)
from database import Database
from middlewares.channel_subscription_middleware import (
    register_required_channel_middleware,
    validate_required_channel_config,
    verify_bot_channel_admin,
)
from middlewares.error_handler_middleware import GlobalErrorHandler
from middlewares.logging_middleware import LoggingMiddleware
from middlewares.rate_limit_middleware import RateLimitMiddleware
from utils.message_manager import MessageManager

# Настройка логирования
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)


def register_rate_limit_middleware(dp: Dispatcher) -> RateLimitMiddleware:
    """Attach one shared limiter to both user-controlled update streams."""
    # Navigation generates several callback updates in quick succession.
    # Keep the shared per-user limiter enabled, but allow normal menu usage.
    middleware = RateLimitMiddleware(max_per_minute=60)
    dp.message.middleware(middleware)
    dp.callback_query.middleware(middleware)
    return middleware


async def main():
    """Запуск бота."""
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN не установлен!")
        return

    validate_required_channel_config(REQUIRED_CHANNEL_ID, REQUIRED_CHANNEL_URL)

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        await verify_bot_channel_admin(bot, REQUIRED_CHANNEL_ID)
    except Exception:
        await bot.session.close()
        raise
    
    # Подключаемся к БД
    await Database.connect()
    await Database.ensure_migrated()
    from handlers._subscription.grants import reconcile_proxy_grants
    from handlers._subscription.platega import reconcile_platega_reversals
    from services.notifications import run_notification_cycle

    async def reconcile_loop():
        while True:
            await reconcile_platega_reversals()
            await reconcile_proxy_grants()
            await asyncio.sleep(60)

    async def notifications_loop():
        # Небольшая пауза перед первым циклом
        await asyncio.sleep(10)
        while True:
            try:
                await run_notification_cycle(bot)
            except Exception as notify_err:
                logger.debug("[NOTIFY] Cycle error: %s", notify_err)
            await asyncio.sleep(60)

    reconciliation_task = asyncio.create_task(reconcile_loop())
    notifications_task = asyncio.create_task(notifications_loop())
    
    # Инициализируем баннер в MessageManager
    MessageManager.set_banner_paths(BANNER_PATHS, BANNER_THEME_PATHS)
    
    # Создаём бота и диспетчер
    dp = Dispatcher(storage=MemoryStorage())

    # Проверяем подписку до фильтров и любых пользовательских обработчиков.
    register_required_channel_middleware(
        dp, bot, REQUIRED_CHANNEL_ID, REQUIRED_CHANNEL_URL
    )
    
    # Регистрируем middleware
    # Порядок регистрации важен: первый middleware становится внешним.
    # Обработчик ошибок должен охватывать rate limit, логирование и хендлеры.
    dp.message.middleware(GlobalErrorHandler())
    dp.callback_query.middleware(GlobalErrorHandler())
    dp.message.middleware(LoggingMiddleware())
    dp.callback_query.middleware(LoggingMiddleware())
    register_rate_limit_middleware(dp)
    
    # Импортируем и регистрируем роутеры
    from handlers.admin import router as admin_router
    from handlers.auth import router as auth_router
    from handlers.keys import router as keys_router
    from handlers.menu import router as menu_router
    from handlers.poll import router as poll_router
    from handlers.subscription import handle_platega_callback
    from handlers.subscription import router as subscription_router
    from handlers.support import router as support_router
    from handlers.telegram_operations import router as operations_router
    
    # Порядок важен: auth первым обрабатывает /start.
    dp.include_router(auth_router)
    dp.include_router(subscription_router)
    dp.include_router(menu_router)
    dp.include_router(keys_router)
    dp.include_router(poll_router)
    dp.include_router(operations_router)
    dp.include_router(support_router)
    dp.include_router(admin_router)

    callback_app = web.Application()
    callback_app.router.add_post(
        "/payments/platega/callback",
        lambda request: handle_platega_callback(request, bot),
    )
    # Внутренний мост веб-кабинета (vpn-admin, 127.0.0.1): создание
    # Platega-платежей тем же кодом, что и кнопки в чате.
    from payments.miniapp_checkout import handle_miniapp_platega_checkout

    callback_app.router.add_post(
        "/internal/miniapp/platega-checkout",
        lambda request: handle_miniapp_platega_checkout(request, bot),
    )
    from payments.miniapp_keys import handle_miniapp_keys_generate, handle_miniapp_keys_reset

    callback_app.router.add_post(
        "/internal/miniapp/keys/generate",
        lambda request: handle_miniapp_keys_generate(request, bot),
    )
    callback_app.router.add_post(
        "/internal/miniapp/keys/reset",
        lambda request: handle_miniapp_keys_reset(request, bot),
    )
    callback_runner = web.AppRunner(callback_app)
    await callback_runner.setup()
    callback_site = web.TCPSite(
        callback_runner, PLATEGA_CALLBACK_HOST, PLATEGA_CALLBACK_PORT
    )
    await callback_site.start()
    logger.info(
        "[PAYMENTS] Platega callback слушает %s:%s",
        PLATEGA_CALLBACK_HOST, PLATEGA_CALLBACK_PORT,
    )
    
    logger.info("[BOT] Запуск polling...")
    
    try:
        await dp.start_polling(bot)
    finally:
        reconciliation_task.cancel()
        notifications_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reconciliation_task
        with contextlib.suppress(asyncio.CancelledError):
            await notifications_task
        await callback_runner.cleanup()
        await Database.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
