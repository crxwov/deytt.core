# ruff: noqa: F401
# -*- coding: utf-8 -*-
"""Публичный фасад тикетов и живой техподдержки."""

import logging
import sys

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import SUPPORT_GROUP_ID
from database import Database
from handlers._support import group as _group
from handlers._support import relay as _relay
from handlers._support import survey as _survey
from handlers._support import tickets as _tickets
from keyboards import (
    back_kb,
    close_ticket_kb,
    main_menu_kb,
    new_ticket_after_close_kb,
    support_confirm_kb,
    support_waiting_kb,
    survey_confirm_kb,
    survey_obfs_type_kb,
    survey_protocol_choice_kb,
    survey_server_choice_kb,
    survey_yes_no_kb,
    ticket_category_kb,
    ticket_preview_kb,
    ticket_protocol_kb,
    ticket_sent_kb,
)
from locales import t
from states import SupportStates
from utils.message_manager import MessageManager


logger = logging.getLogger(__name__)
router = Router(name="support")
MIN_TICKET_LENGTH = 10
MIN_SUPPORT_DESC_LENGTH = 3
SURVEY_HYSTERIA = [
    ("server_used", "survey_q_server_used", "server_choice"),
    ("app_version", "survey_q_app_version", "yes_no"),
]
SURVEY_AWG = [
    ("obfs_type", "survey_q_obfs_type", "obfs"),
    ("server_used", "survey_q_server_used", "server_choice"),
    ("app_version", "survey_q_app_version", "yes_no"),
]


def _deps():
    """Даёт реализациям доступ к monkeypatch-совместимому публичному фасаду."""
    return sys.modules[__name__]


def _get_survey_questions(protocol: str) -> list:
    return _survey.get_survey_questions(
        protocol, hysteria=SURVEY_HYSTERIA, awg=SURVEY_AWG
    )


async def _get_user_lang(tg_id: int) -> str:
    user = await Database.get_user(tg_id)
    return user.get("lang", "ru") if user else "ru"


async def _show_survey_question(
    bot, chat_id: int, lang: str, question: tuple
):
    await _survey.show_survey_question(
        bot, chat_id, lang, question, deps=_deps()
    )


def _format_answer(lang: str, q_key: str, answer_val: str) -> str:
    return _survey.format_answer(lang, q_key, answer_val, translate=t)


def _readable_q_name(lang: str, q_key: str) -> str:
    return _survey.readable_question_name(lang, q_key, translate=t)


async def start_ticket_flow(callback: CallbackQuery):
    await _tickets.start_ticket_flow(callback, deps=_deps())


@router.callback_query(F.data.startswith("ticket_cat_"))
async def ticket_select_category(callback: CallbackQuery, state: FSMContext):
    await _tickets.ticket_select_category(callback, state, deps=_deps())


@router.callback_query(F.data.startswith("ticket_proto_"))
async def ticket_select_protocol(callback: CallbackQuery, state: FSMContext):
    await _tickets.ticket_select_protocol(callback, state, deps=_deps())


@router.callback_query(F.data == "ticket_add_details")
async def ticket_add_details(callback: CallbackQuery, state: FSMContext):
    await _tickets.ticket_add_details(callback, state, deps=_deps())


@router.message(SupportStates.waiting_for_ticket_details)
async def process_ticket_details(message: Message, state: FSMContext):
    await _tickets.process_ticket_details(message, state, deps=_deps())


@router.callback_query(F.data == "ticket_edit_details")
async def ticket_edit_details(callback: CallbackQuery, state: FSMContext):
    await _tickets.ticket_edit_details(callback, state, deps=_deps())


@router.callback_query(F.data == "ticket_send")
async def send_ticket(callback: CallbackQuery, state: FSMContext):
    await _tickets.send_ticket(callback, state, deps=_deps())


@router.callback_query(F.data == "back_ticket_category")
async def back_to_ticket_category(callback: CallbackQuery, state: FSMContext):
    await _tickets.back_to_ticket_category(callback, state, deps=_deps())


async def start_support_flow(callback: CallbackQuery):
    await _survey.start_support_flow(callback, deps=_deps())


@router.callback_query(F.data == "support_yes")
async def support_confirmed(callback: CallbackQuery, state: FSMContext):
    await _survey.support_confirmed(callback, state, deps=_deps())


@router.callback_query(
    SupportStates.survey,
    F.data.in_(["survey_proto_hysteria", "survey_proto_awg"]),
)
async def survey_proto_choice(callback: CallbackQuery, state: FSMContext):
    await _survey.survey_proto_choice(callback, state, deps=_deps())


@router.callback_query(SupportStates.survey, F.data == "survey_back_step")
async def survey_back_step(callback: CallbackQuery, state: FSMContext):
    await _survey.survey_back_step(callback, state, deps=_deps())


@router.callback_query(SupportStates.survey, F.data == "survey_back_to_start")
async def survey_back_to_start(callback: CallbackQuery, state: FSMContext):
    await _survey.survey_back_to_start(callback, state, deps=_deps())


@router.callback_query(SupportStates.survey, F.data.startswith("survey_"))
async def process_survey_answer(callback: CallbackQuery, state: FSMContext):
    await _survey.process_survey_answer(callback, state, deps=_deps())


@router.callback_query(F.data == "support_request_description")
async def support_request_description(callback: CallbackQuery, state: FSMContext):
    await _survey.support_request_description(callback, state, deps=_deps())


@router.message(SupportStates.waiting_for_support_description)
async def process_support_description(message: Message, state: FSMContext):
    await _survey.process_support_description(message, state, deps=_deps())


@router.callback_query(F.data == "support_send_survey")
async def send_support_survey(callback: CallbackQuery, state: FSMContext):
    await _survey.send_support_survey(callback, state, deps=_deps())


@router.callback_query(F.data == "back_support_confirm")
async def back_to_support_confirm(callback: CallbackQuery, state: FSMContext):
    await _survey.back_to_support_confirm(callback, state, deps=_deps())


@router.callback_query(F.data == "ticket_close")
async def close_ticket(callback: CallbackQuery, state: FSMContext):
    await _tickets.close_ticket(callback, state, deps=_deps())


@router.message(F.chat.id == SUPPORT_GROUP_ID)
async def handle_group_messages(message: Message):
    await _group.handle_group_messages(message, deps=_deps())


@router.message(F.chat.type == "private")
async def forward_user_message_to_support(message: Message):
    await _relay.forward_user_message_to_support(message, deps=_deps())
