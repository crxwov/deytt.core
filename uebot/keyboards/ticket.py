# -*- coding: utf-8 -*-
"""Клавиатуры тикетов (Сценарий А: структурированный баг-репорт)."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def ticket_category_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Выбор категории тикета"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "ticket_cat_bug_report"), callback_data="ticket_cat_bug_report")],
        [InlineKeyboardButton(text=t(lang, "ticket_cat_key_not_work"), callback_data="ticket_cat_key_not_work")],
        [InlineKeyboardButton(text=t(lang, "ticket_cat_other"), callback_data="ticket_cat_other")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def ticket_protocol_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Выбор протокола для тикета 'не работает ключ'"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "ticket_protocol_hysteria"), callback_data="ticket_proto_hysteria")],
        [InlineKeyboardButton(text=t(lang, "ticket_protocol_awg"), callback_data="ticket_proto_awg")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_ticket_category")],
    ])


def ticket_preview_kb(lang: str = "ru", has_details: bool = False) -> InlineKeyboardMarkup:
    """Предпросмотр тикета перед отправкой"""
    buttons = [
        [InlineKeyboardButton(text=t(lang, "ticket_send"), callback_data="ticket_send")],
    ]
    if has_details:
        buttons.append([InlineKeyboardButton(text=t(lang, "ticket_edit_details"), callback_data="ticket_edit_details")])
    else:
        buttons.append([InlineKeyboardButton(text=t(lang, "ticket_add_details"), callback_data="ticket_add_details")])
    buttons.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_ticket_category")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def ticket_sent_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Клавиатура после отправки тикета"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])


def close_ticket_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Закрытие тикета"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "ticket_close"), callback_data="ticket_close")],
    ])


def new_ticket_after_close_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Создать новый тикет после закрытия"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "ticket_create_new"), callback_data="menu_ticket")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])
