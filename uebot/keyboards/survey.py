# -*- coding: utf-8 -*-
"""Клавиатуры опросника техподдержки."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from locales import t


def survey_protocol_choice_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Выбор протокола в начале опросника техподдержки"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 happ", callback_data="survey_proto_hysteria")],
        [InlineKeyboardButton(text="🛡️ amneziawg", callback_data="survey_proto_awg")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_support_confirm")],
    ])


def survey_yes_no_kb(question_callback: str, lang: str = "ru") -> InlineKeyboardMarkup:
    """Да/Нет для опросника"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=t(lang, "answer_yes"), callback_data=f"survey_{question_callback}_yes"),
            InlineKeyboardButton(text=t(lang, "answer_no"), callback_data=f"survey_{question_callback}_no"),
        ],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="survey_back_step")],
    ])


def survey_obfs_type_kb(question_callback: str, lang: str = "ru") -> InlineKeyboardMarkup:
    """Единый стандартный тип AmneziaWG для опросника."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "obfs_standard"), callback_data=f"survey_{question_callback}_standard")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="survey_back_step")],
    ])


def survey_server_choice_kb(question_callback: str, lang: str = "ru") -> InlineKeyboardMarkup:
    """Выбор сервера для опросника"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "answer_all_servers"), callback_data=f"survey_{question_callback}_all")],
        [InlineKeyboardButton(text=t(lang, "answer_specific_server"), callback_data=f"survey_{question_callback}_specific")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="survey_back_step")],
    ])


def survey_confirm_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Подтверждение перед отправкой опросника"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "survey_confirm_yes"), callback_data="support_send_survey")],
        [InlineKeyboardButton(text=t(lang, "survey_confirm_no"), callback_data="survey_back_to_start")],
        [InlineKeyboardButton(text=t(lang, "btn_back"), callback_data="back_main")],
    ])
