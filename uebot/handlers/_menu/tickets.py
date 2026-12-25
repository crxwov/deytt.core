# -*- coding: utf-8 -*-
"""Тикеты и техподдержка из главного меню: открытие активного тикета, редиректы."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import Database
from utils.message_manager import MessageManager

from handlers._menu import common as _common

router = Router(name="menu_tickets")


@router.callback_query(F.data.startswith("open_ticket_"))
async def open_active_ticket(callback: CallbackQuery):
    """Открытие активного тикета из главного меню."""
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await _common._get_user_lang(tg_id)
    
    ticket_id = int(callback.data.replace("open_ticket_", ""))
    
    # Проверяем что тикет принадлежит пользователю и открыт
    tickets = await Database.get_open_tickets(tg_id)
    ticket = next((t for t in tickets if t["id"] == ticket_id), None)
    
    if not ticket:
        # Тикет уже закрыт или не найден — показываем главное меню
        await _common._show_main_menu(callback)
        return
    
    # Показываем информацию о тикете с кнопкой закрытия
    from keyboards import support_waiting_kb
    ticket_info = (
        f"🎫 <b>тикет #{ticket['id']}</b>\n\n"
        f"статус: ожидание ответа\n"
        f"создан: {ticket['created_at'].strftime('%d.%m %H:%M') if ticket.get('created_at') else 'неизвестно'}\n\n"
        f"⏳ специалист скоро ответит. пожалуйста, не покидайте этот чат."
    )
    await MessageManager.send_or_edit(
        callback.bot, callback.message.chat.id,
        ticket_info,
        reply_markup=support_waiting_kb(lang),
        parse_mode="HTML",
        banner_name="support",
    )


@router.callback_query(F.data == "menu_support")
async def menu_support_redirect(callback: CallbackQuery):
    """Перенаправление из 'тех поддержка' в отдельный флоу техподдержки."""
    await callback.answer()
    from handlers.support import start_support_flow
    await start_support_flow(callback)


@router.callback_query(F.data == "menu_ticket")
async def menu_ticket_redirect(callback: CallbackQuery):
    """Перенаправление из 'отправить тикет' в отдельный флоу тикетов."""
    await callback.answer()
    from handlers.support import start_ticket_flow
    await start_ticket_flow(callback)
