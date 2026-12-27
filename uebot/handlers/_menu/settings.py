# -*- coding: utf-8 -*-
"""Настройки: экран, привязка Gmail, выбор и сохранение темы оформления."""

import contextlib
import logging
from pathlib import Path
import secrets
import sys
import time

_SHARED_PARENT = str(Path(__file__).resolve().parents[3])
if _SHARED_PARENT not in sys.path:
    sys.path.insert(0, _SHARED_PARENT)
from shared.async_tasks import spawn_background_task  # noqa: E402

logger = logging.getLogger(__name__)
from aiogram import F, Router
from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards import (
    gmail_cancel_kb,
    gmail_code_kb,
    gmail_manage_kb,
    gmail_unlink_confirm_kb,
    settings_kb,
    theme_kb,
)
from locales import t
from services.email_service import is_valid_email, send_verification_code
from utils.message_manager import MessageManager

from handlers._menu import common as _common

router = Router(name="menu_settings")


_EMAIL_SEND_COOLDOWN_SEC = 60
_EMAIL_SEND_HOURLY_LIMIT = 5
_email_send_hits: dict[str, list[float]] = {}


def _check_email_send_limit(tg_id: int, email_text: str) -> bool:
    now = time.monotonic()
    keys = (f"u:{tg_id}", f"e:{email_text.strip().lower()}")
    pruned: dict[str, list[float]] = {}
    for key in keys:
        hits = [t for t in _email_send_hits.get(key, []) if now - t < 3600]
        pruned[key] = hits
        if len(hits) >= _EMAIL_SEND_HOURLY_LIMIT:
            _email_send_hits[key] = hits
            return False
        if hits and now - hits[-1] < _EMAIL_SEND_COOLDOWN_SEC:
            _email_send_hits[key] = hits
            return False
    for key in keys:
        pruned[key].append(now)
        _email_send_hits[key] = pruned[key]
    if len(_email_send_hits) > 5000:
        stale = [k for k, v in _email_send_hits.items() if not v or now - v[-1] >= 3600]
        for k in stale:
            _email_send_hits.pop(k, None)
    return True


class LinkGmailState(StatesGroup):
    waiting_for_email = State()
    waiting_for_code = State()


@router.callback_query(F.data == "menu_settings")
async def show_settings(callback: CallbackQuery, state: FSMContext = None):
    """Показывает настройки оформления, языка и привязки Gmail."""
    if state:
        await state.clear()
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await _common._get_user_lang(tg_id)
    user = await Database.get_user(tg_id)
    email = user.get("email") if user else None

    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        t(lang, "settings_title"),
        reply_markup=settings_kb(lang, user_email=email),
        parse_mode="HTML",
        banner_name="settings",
    )


@router.callback_query(F.data == "settings_gmail")
async def show_gmail_settings(callback: CallbackQuery, state: FSMContext):
    """Показывает статус привязки Gmail или запускает ввод почты."""
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await _common._get_user_lang(tg_id)
    user = await Database.get_user(tg_id)
    email = user.get("email") if user else None

    if email:
        text = (
            f"📧 <b>привязанный gmail</b>\n\n"
            f"к вашему аккаунту привязана почта:\n<code>{email}</code>\n\n"
            f"при входе на сайте <b>deytt.space</b> через кнопку «продолжить с Google» или по коду с этой почты "
            f"вы автоматически войдёте в этот аккаунт со всеми вашими подписками и ключами."
        )
        await MessageManager.send_or_edit(
            callback.bot,
            callback.message.chat.id,
            text,
            reply_markup=gmail_manage_kb(lang),
            parse_mode="HTML",
            banner_name="settings",
        )
        return

    # Если почта не привязана — запускаем FSM ввода почты
    await state.set_state(LinkGmailState.waiting_for_email)
    text = (
        "📧 <b>привязать gmail</b>\n\n"
        "введите ваш адрес электронной почты (например, <code>example@gmail.com</code>):\n\n"
        "на эту почту придёт 6-значный проверочный код. после привязки вы сможете в один клик "
        "входить в личный кабинет на сайте <b>deytt.space</b> через Google."
    )
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=gmail_cancel_kb(lang),
        parse_mode="HTML",
        banner_name="settings",
    )


@router.callback_query(F.data == "settings_gmail_change")
async def change_gmail(callback: CallbackQuery, state: FSMContext):
    """Запуск смены привязанной почты."""
    await callback.answer()
    lang = await _common._get_user_lang(callback.from_user.id)
    await state.set_state(LinkGmailState.waiting_for_email)
    text = (
        "📧 <b>изменение gmail</b>\n\n"
        "введите новый адрес электронной почты (например, <code>example@gmail.com</code>):\n\n"
        "на него придёт 6-значный код подтверждения."
    )
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=gmail_cancel_kb(lang),
        parse_mode="HTML",
        banner_name="settings",
    )


@router.callback_query(F.data == "settings_gmail_unlink")
async def unlink_gmail_prompt(callback: CallbackQuery):
    """Запрос подтверждения отвязки почты."""
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await _common._get_user_lang(tg_id)
    user = await Database.get_user(tg_id)
    email = user.get("email") if user else ""
    text = (
        f"вы действительно хотите отвязать почту <code>{email}</code>?\n\n"
        f"после отвязки автоматический вход в этот аккаунт через Google на сайте перестанет работать."
    )
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        text,
        reply_markup=gmail_unlink_confirm_kb(lang),
        parse_mode="HTML",
        banner_name="settings",
    )


@router.callback_query(F.data == "settings_gmail_unlink_confirm")
async def unlink_gmail_confirmed(callback: CallbackQuery, state: FSMContext):
    """Подтверждённая отвязка почты."""
    if state:
        await state.clear()
    tg_id = callback.from_user.id
    await Database.update_email(tg_id, None)
    await callback.answer("почта отвязана", show_alert=True)
    await show_settings(callback, state=state)


class EmailInputFilter(BaseFilter):
    """Пропускает ввод email: либо в состоянии waiting_for_email, либо если прислан валидный email при сброшенном состоянии."""
    async def __call__(self, message: Message, state: FSMContext) -> bool:
        if not message.text or message.chat.type != "private":
            return False
        text = message.text.strip()
        if text.startswith("/"):
            return False
        current_state = await state.get_state()
        if current_state == LinkGmailState.waiting_for_email.state:
            return True
        if current_state is None and is_valid_email(text):
            return True
        return False


class CodeInputFilter(BaseFilter):
    """Пропускает ввод 6-значного проверочного кода."""
    async def __call__(self, message: Message, state: FSMContext) -> bool:
        if not message.text or message.chat.type != "private":
            return False
        text = message.text.strip()
        if text.startswith("/"):
            return False
        current_state = await state.get_state()
        if current_state == LinkGmailState.waiting_for_code.state:
            return True
        if current_state is None and len(text) == 6 and text.isdigit():
            pending = await Database.get_latest_pending_email_code(message.from_user.id, purpose="link")
            if pending:
                return True
        return False


@router.message(EmailInputFilter())
async def process_email_input(message: Message, state: FSMContext):
    """Обработка ввода адреса электронной почты в едином окне."""
    # Удаляем входящее сообщение пользователя, чтобы чат оставался чистым
    with contextlib.suppress(Exception):
        await message.delete()

    email_text = (message.text or "").strip().lower()
    tg_id = message.from_user.id
    lang = await _common._get_user_lang(tg_id)

    if not is_valid_email(email_text):
        await MessageManager.send_or_edit(
            message.bot,
            message.chat.id,
            "⚠️ некорректный формат адреса почты.\n\n"
            "пожалуйста, введите корректный email (например, <code>example@gmail.com</code>):",
            reply_markup=gmail_cancel_kb(lang),
            parse_mode="HTML",
            banner_name="settings",
        )
        return

    # Проверяем, не привязана ли эта почта к ДРУГОМУ реальному Telegram-аккаунту
    already_user = await Database.get_user_by_email(email_text)
    if already_user and already_user.get("tg_id") != tg_id:
        other_tg_id = already_user.get("tg_id")
        # Если это реальный Telegram-пользователь (tg_id < 100_000_000_000)
        if other_tg_id and other_tg_id < 100_000_000_000:
            await MessageManager.send_or_edit(
                message.bot,
                message.chat.id,
                "⚠️ эта почта уже привязана к другому Telegram-аккаунту.\n\n"
                "используйте другую почту или отвяжите её от прежнего аккаунта:",
                reply_markup=gmail_cancel_kb(lang),
                parse_mode="HTML",
                banner_name="settings",
            )
            return
        # Для временных веб-аккаунтов Google/Email (tg_id >= 100_000_000_000) разрешаем объединение

    if not _check_email_send_limit(tg_id, email_text):
        await MessageManager.send_or_edit(
            message.bot,
            message.chat.id,
            "⏳ слишком частые запросы кода. подождите минуту и попробуйте снова.",
            reply_markup=gmail_cancel_kb(lang),
            parse_mode="HTML",
            banner_name="settings",
        )
        return

    # Генерируем 6-значный код
    code = f"{secrets.randbelow(900000) + 100000}"
    await Database.create_email_code(email_text, code, tg_id=tg_id, purpose="link")
    spawn_background_task(
        send_verification_code(email_text, code, purpose="link"),
        name="bot-email-code-link",
        logger=logger,
    )

    await state.update_data(target_email=email_text)
    await state.set_state(LinkGmailState.waiting_for_code)

    # Обновляем первое окно бота: почта и статус ожидания без галочки
    waiting_text = (
        f"📧 почта: <code>{email_text}</code>\n"
        f"⏳ статус подтверждения: <b>ожидание кода</b>\n\n"
        f"на эту почту отправлен 6-значный проверочный код.\n"
        f"введите код из письма для подтверждения привязки:"
    )
    await MessageManager.send_or_edit(
        message.bot,
        message.chat.id,
        waiting_text,
        reply_markup=gmail_code_kb(lang),
        parse_mode="HTML",
        banner_name="settings",
    )


@router.callback_query(F.data == "settings_gmail_resend")
async def resend_gmail_code(callback: CallbackQuery, state: FSMContext):
    """Повторная отправка кода."""
    tg_id = callback.from_user.id
    lang = await _common._get_user_lang(tg_id)
    data = await state.get_data()
    email_text = data.get("target_email")
    if not email_text:
        pending = await Database.get_latest_pending_email_code(tg_id, purpose="link")
        if pending:
            email_text = pending.get("email")
            await state.update_data(target_email=email_text)
            await state.set_state(LinkGmailState.waiting_for_code)
        else:
            await callback.answer("сессия ввода истекла, введите email заново", show_alert=True)
            await show_gmail_settings(callback, state)
            return

    if not _check_email_send_limit(tg_id, email_text):
        await callback.answer("подождите минуту перед повторной отправкой кода", show_alert=True)
        return

    code = f"{secrets.randbelow(900000) + 100000}"
    await Database.create_email_code(email_text, code, tg_id=tg_id, purpose="link")
    spawn_background_task(
        send_verification_code(email_text, code, purpose="link"),
        name="bot-email-code-link",
        logger=logger,
    )

    await callback.answer("новый код отправлен на почту", show_alert=False)

    resend_text = (
        f"📧 почта: <code>{email_text}</code>\n"
        f"⏳ статус подтверждения: <b>ожидание кода</b>\n\n"
        f"🔄 новый проверочный код отправлен на почту.\n"
        f"введите 6-значный код из письма для подтверждения привязки:"
    )
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        resend_text,
        reply_markup=gmail_code_kb(lang),
        parse_mode="HTML",
        banner_name="settings",
    )


@router.message(CodeInputFilter())
async def process_code_input(message: Message, state: FSMContext):
    """Обработка ввода 6-значного проверочного кода в едином окне."""
    # Удаляем входящее сообщение с кодом
    with contextlib.suppress(Exception):
        await message.delete()

    code_text = (message.text or "").strip()
    tg_id = message.from_user.id
    data = await state.get_data()
    email_text = data.get("target_email")
    lang = await _common._get_user_lang(tg_id)

    if not email_text:
        pending = await Database.get_latest_pending_email_code(tg_id, purpose="link")
        if pending:
            email_text = pending.get("email")
            await state.update_data(target_email=email_text)
            await state.set_state(LinkGmailState.waiting_for_code)
        else:
            await state.clear()
            await MessageManager.send_or_edit(
                message.bot,
                message.chat.id,
                t(lang, "settings_title"),
                reply_markup=settings_kb(lang),
                parse_mode="HTML",
                banner_name="settings",
            )
            return

    valid = await Database.verify_email_code(email_text, code_text, purpose="link", tg_id=tg_id)
    if not valid:
        invalid_text = (
            f"📧 почта: <code>{email_text}</code>\n"
            f"⏳ статус подтверждения: <b>ожидание кода</b>\n\n"
            f"❌ неверный код или срок его действия истёк.\n"
            f"проверьте цифры из письма и попробуйте снова, либо нажмите «отправить код повторно»:"
        )
        await MessageManager.send_or_edit(
            message.bot,
            message.chat.id,
            invalid_text,
            reply_markup=gmail_code_kb(lang),
            parse_mode="HTML",
            banner_name="settings",
        )
        return

    # Код подтверждён — сохраняем привязку!
    updated = await Database.update_email(tg_id, email_text)
    if not updated:
        await MessageManager.send_or_edit(
            message.bot,
            message.chat.id,
            "⚠️ не удалось привязать эту почту: возможно, она уже занята другим аккаунтом.",
            reply_markup=gmail_cancel_kb(lang),
            parse_mode="HTML",
            banner_name="settings",
        )
        return
    await state.clear()

    # Возвращаем в меню настроек с временной надписью об успешном подтверждении
    success_text = (
        f"✅ <b>всё подтверждено, можете использовать!</b>\n\n"
        f"почта <code>{email_text}</code> успешно привязана к вашему аккаунту.\n"
        f"теперь вы можете в один клик входить на сайте <b>deytt.space</b> через Google со всеми вашими подписками и ключами.\n\n"
        f"{t(lang, 'settings_title')}"
    )
    await MessageManager.send_or_edit(
        message.bot,
        message.chat.id,
        success_text,
        reply_markup=settings_kb(lang, user_email=email_text),
        parse_mode="HTML",
        banner_name="settings",
    )


async def _render_theme_select(callback: CallbackQuery):
    tg_id = callback.from_user.id
    lang = await _common._get_user_lang(tg_id)
    theme = await _common._get_user_theme(tg_id)
    theme_label = t(lang, {"theme1": "theme_1", "theme2": "theme_2", "theme3": "theme_3"}[theme])
    await MessageManager.send_or_edit(
        callback.bot,
        callback.message.chat.id,
        f"{t(lang, 'theme_title')}\n\n{t(lang, 'theme_current', theme=theme_label)}",
        reply_markup=theme_kb(lang, theme),
        parse_mode="HTML",
        banner_name="theme",
    )


@router.callback_query(F.data == "settings_theme")
async def show_theme_select(callback: CallbackQuery):
    """Показывает выбор одной из трёх тем."""
    await callback.answer()
    await _render_theme_select(callback)


@router.callback_query(F.data.startswith("theme_select_"))
async def change_theme(callback: CallbackQuery):
    """Сохраняет тему пользователя и сразу обновляет окно."""
    theme = callback.data.removeprefix("theme_select_")
    lang = await _common._get_user_lang(callback.from_user.id)
    if theme not in _common.VALID_THEMES:
        await callback.answer(t(lang, "error_generic"), show_alert=True)
        return

    updated = await Database.update_theme(callback.from_user.id, theme)
    if not updated:
        await callback.answer(t(lang, "error_generic"), show_alert=True)
        return

    MessageManager.remember_theme(callback.from_user.id, theme)
    await callback.answer(t(lang, "theme_saved"))
    await _render_theme_select(callback)
