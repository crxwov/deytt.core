# -*- coding: utf-8 -*-
"""Админские команды для бота — разблокировка пользователей."""

import logging
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.filters import Command

from config import ADMIN_TG_ID
from database import Database
from keyboards import back_kb
from locales import t
from utils.message_manager import MessageManager

logger = logging.getLogger(__name__)

router = Router(name="admin")


@router.callback_query(F.data.startswith("admin_unblock_"))
async def admin_unblock_user(callback: CallbackQuery):
    """Разблокировка пользователя по callback из админки."""
    tg_id_str = callback.data.split("_")[-1]
    
    if not tg_id_str.isdigit():
        await callback.answer("❌ неверный id", show_alert=True)
        return
    
    tg_id = int(tg_id_str)
    
    # Проверка прав администратора
    if callback.from_user.id != ADMIN_TG_ID:
        await callback.answer("❌ недоступно", show_alert=True)
        return
    
    try:
        success = await Database.unblock_user(tg_id)
        if success:
            await callback.answer("✅ пользователь разблокирован", show_alert=True)
            
            # Уведомление пользователю
            try:
                await MessageManager.send_or_edit(
                    callback.bot, tg_id,
                    "🟢 вы разблокированы. введите ваш ключ заново: /start",
                    banner_name="menu",
                )
            except Exception as e:
                logger.warning(f"[ADMIN] Не удалось уведомить пользователя {tg_id}: {e}")
            
            # Логирование
            await Database.log_action(tg_id, "admin_unblocked")
        else:
            await callback.answer("❌ ошибка разблокировки", show_alert=True)
    except Exception as e:
        logger.error(f"[ADMIN] Ошибка разблокировки: {e}")
        await callback.answer("❌ внутренняя ошибка", show_alert=True)


@router.callback_query(F.data.startswith("admin_block_"))
async def admin_block_user(callback: CallbackQuery):
    """Блокировка пользователя по callback из админки."""
    tg_id_str = callback.data.split("_")[-1]
    
    if not tg_id_str.isdigit():
        await callback.answer("❌ неверный id", show_alert=True)
        return
    
    tg_id = int(tg_id_str)
    
    # Проверка прав администратора
    if callback.from_user.id != ADMIN_TG_ID:
        await callback.answer("❌ недоступно", show_alert=True)
        return
    
    try:
        success = await Database.block_user(tg_id)
        if success:
            try:
                from utils import admin_client

                await admin_client.revoke_user_plans(tg_id, reason="admin_block")
            except Exception as e:
                logger.warning(f"[ADMIN] Не удалось отозвать планы пользователя {tg_id}: {e}")
            try:
                from handlers.keys import _remove_all_user_awg_peers, _sync_xray_clients

                await _remove_all_user_awg_peers(tg_id)
                await _sync_xray_clients()
            except Exception as e:
                logger.warning(f"[ADMIN] Не удалось удалить пиры/синхронизировать Xray при бане {tg_id}: {e}")

            await callback.answer("🔒 пользователь заблокирован", show_alert=True)
            
            # Уведомление пользователю
            try:
                await MessageManager.send_or_edit(
                    callback.bot, tg_id,
                    "🚫 вы заблокированы. обратитесь в поддержку.",
                    banner_name="support",
                )
            except Exception as e:
                logger.warning(f"[ADMIN] Не удалось уведомить пользователя {tg_id}: {e}")
            
            # Логирование
            await Database.log_action(tg_id, "admin_blocked")
        else:
            await callback.answer("❌ ошибка блокировки", show_alert=True)
    except Exception as e:
        logger.error(f"[ADMIN] Ошибка блокировки: {e}")
        await callback.answer("❌ внутренняя ошибка", show_alert=True)


@router.message(Command("broadcast_update"))
async def cmd_broadcast_update(message: Message):
    """Рассылка обновления приложения пользователям: /broadcast_update 0.11.120"""
    if message.from_user.id != ADMIN_TG_ID:
        return

    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(
            "использование:\n<code>/broadcast_update 0.11.120</code>",
            parse_mode="HTML",
        )
        return

    version = parts[1].strip()
    from services.update_broadcaster import broadcast_app_update
    await broadcast_app_update(message.bot, version=version, status_chat_id=message.chat.id)


@router.message(Command("send_quality_poll"))
async def cmd_send_quality_poll(message: Message):
    """Тестовая отправка еженедельного опроса себе: /send_quality_poll"""
    if message.from_user.id != ADMIN_TG_ID:
        return

    from handlers.poll import send_quality_poll_to_user
    sent = await send_quality_poll_to_user(message.bot, message.from_user.id)
    if sent:
        await message.reply("опрос отправлен.")
    else:
        await message.reply("ошибка отправки опроса.")


@router.message(Command("ad_stats"))
async def cmd_ad_stats(message: Message):
    """Статистика переходов по ссылкам ?start=ad_* / ?start=src_*."""
    if not message.from_user or message.from_user.id != ADMIN_TG_ID:
        return

    parts = (message.text or "").strip().split(maxsplit=1)
    tag_filter = None
    if len(parts) == 2 and parts[1].strip():
        raw_tag = parts[1].strip().lower()
        tag_filter = raw_tag if raw_tag.startswith(("ad_", "src_")) else f"ad_{raw_tag}"

    rows = await Database.get_start_source_stats(tag=tag_filter)
    if not rows:
        await message.reply(
            "пока нет переходов по рекламным ссылкам.\n"
            "формат ссылки: <code>https://t.me/deyttbot?start=ad_tonads</code>",
            parse_mode="HTML",
        )
        return

    lines = [
        f"<code>{row['tag']}</code> — переходов: {row['clicks']}, уников: {row['unique_users']}, оплатили: {row['paid_users']}"
        for row in rows
    ]
    await message.reply("\n".join(lines), parse_mode="HTML")


