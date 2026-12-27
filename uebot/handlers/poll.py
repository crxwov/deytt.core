# -*- coding: utf-8 -*-
"""Еженедельный опрос качества сети и работы VPN."""

import asyncio
import contextlib
import logging
from pathlib import Path
import sys

_SHARED_PARENT = str(Path(__file__).resolve().parents[2])
if _SHARED_PARENT not in sys.path:
    sys.path.insert(0, _SHARED_PARENT)
from shared.async_tasks import spawn_background_task  # noqa: E402

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from database import Database

logger = logging.getLogger(__name__)

router = Router(name="network_quality_poll")


class PollState(StatesGroup):
    waiting_for_comment = State()


def get_poll_rating_kb() -> InlineKeyboardMarkup:
    """Клавиатура с оценками от 1 до 10."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="1", callback_data="poll_rate:1"),
                InlineKeyboardButton(text="2", callback_data="poll_rate:2"),
                InlineKeyboardButton(text="3", callback_data="poll_rate:3"),
                InlineKeyboardButton(text="4", callback_data="poll_rate:4"),
                InlineKeyboardButton(text="5", callback_data="poll_rate:5"),
            ],
            [
                InlineKeyboardButton(text="6", callback_data="poll_rate:6"),
                InlineKeyboardButton(text="7", callback_data="poll_rate:7"),
                InlineKeyboardButton(text="8", callback_data="poll_rate:8"),
                InlineKeyboardButton(text="9", callback_data="poll_rate:9"),
                InlineKeyboardButton(text="10", callback_data="poll_rate:10"),
            ],
        ]
    )


def get_poll_country_kb(score: int) -> InlineKeyboardMarkup:
    """Выбор проблемной локации."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="nl", callback_data=f"poll_geo:{score}:nl"),
                InlineKeyboardButton(text="de", callback_data=f"poll_geo:{score}:de"),
                InlineKeyboardButton(text="fi", callback_data=f"poll_geo:{score}:fi"),
            ],
            [
                InlineKeyboardButton(text="it", callback_data=f"poll_geo:{score}:it"),
                InlineKeyboardButton(text="все", callback_data=f"poll_geo:{score}:all"),
            ],
        ]
    )


def get_poll_proto_kb(score: int, country: str) -> InlineKeyboardMarkup:
    """Выбор проблемного протокола."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="happ", callback_data=f"poll_proto:{score}:{country}:happ"),
                InlineKeyboardButton(text="vless", callback_data=f"poll_proto:{score}:{country}:vless"),
                InlineKeyboardButton(text="trojan", callback_data=f"poll_proto:{score}:{country}:trojan"),
            ],
            [
                InlineKeyboardButton(text="hysteria", callback_data=f"poll_proto:{score}:{country}:hysteria"),
                InlineKeyboardButton(text="awg", callback_data=f"poll_proto:{score}:{country}:awg"),
                InlineKeyboardButton(text="не знаю", callback_data=f"poll_proto:{score}:{country}:unknown"),
            ],
        ]
    )


def get_poll_skip_kb(score: int, country: str, proto: str) -> InlineKeyboardMarkup:
    """Кнопка отправки без текстового комментария."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="отправить без комментария", callback_data=f"poll_skip:{score}:{country}:{proto}")]
        ]
    )


async def _auto_delete_message(bot, chat_id: int, message_id: int, delay_seconds: int = 15) -> None:
    """Удаляет сообщение через delay_seconds секунд."""
    await asyncio.sleep(delay_seconds)
    with contextlib.suppress(Exception):
        await bot.delete_message(chat_id=chat_id, message_id=message_id)


async def send_quality_poll_to_user(bot, tg_id: int) -> bool:
    """Отправляет пользователю еженедельный опрос качества."""
    try:
        await bot.send_message(
            tg_id,
            "оцените соединение на этой неделе.",
            reply_markup=get_poll_rating_kb(),
        )
        return True
    except Exception as exc:
        logger.debug("[POLL] Не удалось отправить опрос tg_id=%s: %s", tg_id, exc)
        return False


_ALLOWED_POLL_COUNTRIES = {"nl", "de", "fi", "it", "all"}
_ALLOWED_POLL_PROTOS = {"happ", "vless", "trojan", "hysteria", "awg", "unknown"}


def _valid_poll_score(raw: str) -> int | None:
    if not raw.isdigit():
        return None
    score = int(raw)
    return score if 1 <= score <= 10 else None


@router.callback_query(F.data.startswith("poll_rate:"))
async def on_poll_rate(callback: CallbackQuery, state: FSMContext):
    """Пользователь выбрал оценку 1..10."""
    await callback.answer()
    parts = callback.data.split(":")
    if len(parts) < 2:
        return
    score = _valid_poll_score(parts[1])
    if score is None:
        return

    if score >= 8:
        # Высокая оценка — сразу благодарим и удаляем через 15 сек
        await Database.record_quality_feedback(
            tg_id=callback.from_user.id,
            rating=score,
            country=None,
            protocol=None,
            comment=None,
        )
        try:
            await callback.message.edit_text("спасибо за ответ", reply_markup=None)
            spawn_background_task(
                _auto_delete_message(
                    callback.bot,
                    callback.message.chat.id,
                    callback.message.message_id,
                    delay_seconds=15,
                ),
                name="poll-auto-delete",
                logger=logger,
            )
        except Exception as exc:
            logger.debug("[POLL] edit error: %s", exc)
        return

    # Оценка 7 и ниже — уточняем локацию
    try:
        await callback.message.edit_text(
            "что именно работало нестабильно?",
            reply_markup=get_poll_country_kb(score),
        )
    except Exception as exc:
        logger.debug("[POLL] edit error: %s", exc)


@router.callback_query(F.data.startswith("poll_geo:"))
async def on_poll_country(callback: CallbackQuery):
    """Пользователь выбрал локацию."""
    await callback.answer()
    parts = callback.data.split(":")
    if len(parts) < 3:
        return
    score = _valid_poll_score(parts[1])
    country = parts[2]
    if score is None or country not in _ALLOWED_POLL_COUNTRIES:
        return

    try:
        await callback.message.edit_text(
            "какой протокол или обход?",
            reply_markup=get_poll_proto_kb(score, country),
        )
    except Exception as exc:
        logger.debug("[POLL] edit error: %s", exc)


@router.callback_query(F.data.startswith("poll_proto:"))
async def on_poll_protocol(callback: CallbackQuery, state: FSMContext):
    """Пользователь выбрал протокол."""
    await callback.answer()
    parts = callback.data.split(":")
    if len(parts) < 4:
        return
    score = _valid_poll_score(parts[1])
    country = parts[2]
    proto = parts[3]
    if score is None or country not in _ALLOWED_POLL_COUNTRIES or proto not in _ALLOWED_POLL_PROTOS:
        return

    await state.set_state(PollState.waiting_for_comment)
    await state.update_data(
        score=score,
        country=country,
        proto=proto,
        poll_msg_id=callback.message.message_id,
    )

    try:
        await callback.message.edit_text(
            "напишите комментарий в ответ или нажмите кнопку ниже.",
            reply_markup=get_poll_skip_kb(score, country, proto),
        )
    except Exception as exc:
        logger.debug("[POLL] edit error: %s", exc)


@router.callback_query(F.data.startswith("poll_skip:"))
async def on_poll_skip(callback: CallbackQuery, state: FSMContext):
    """Отправка отзыва без текстового комментария."""
    await callback.answer()
    await state.clear()
    parts = callback.data.split(":")
    score = _valid_poll_score(parts[1]) if len(parts) > 1 else 7
    if score is None:
        return
    country = parts[2] if len(parts) > 2 and parts[2] in _ALLOWED_POLL_COUNTRIES else None
    proto = parts[3] if len(parts) > 3 and parts[3] in _ALLOWED_POLL_PROTOS else None

    await Database.record_quality_feedback(
        tg_id=callback.from_user.id,
        rating=score,
        country=country,
        protocol=proto,
        comment=None,
    )

    try:
        await callback.message.edit_text("спасибо за ответ", reply_markup=None)
        spawn_background_task(
            _auto_delete_message(
                callback.bot,
                callback.message.chat.id,
                callback.message.message_id,
                delay_seconds=15,
            ),
            name="poll-auto-delete",
            logger=logger,
        )
    except Exception as exc:
        logger.debug("[POLL] edit error: %s", exc)


@router.message(PollState.waiting_for_comment)
async def on_poll_comment_text(message: Message, state: FSMContext):
    """Пользователь прислал текстовый комментарий."""
    data = await state.get_data()
    score = data.get("score", 7)
    country = data.get("country")
    proto = data.get("proto")
    poll_msg_id = data.get("poll_msg_id")
    user_comment = (message.text or "").strip()[:1000]

    await state.clear()

    await Database.record_quality_feedback(
        tg_id=message.from_user.id,
        rating=score,
        country=country,
        protocol=proto,
        comment=user_comment,
    )

    # Удаляем сообщение пользователя для чистоты диалога
    with contextlib.suppress(Exception):
        await message.delete()

    # Редактируем исходное опросное сообщение
    if poll_msg_id:
        try:
            await message.bot.edit_message_text(
                "спасибо за ответ",
                chat_id=message.chat.id,
                message_id=poll_msg_id,
                reply_markup=None,
            )
            spawn_background_task(
                _auto_delete_message(
                    message.bot,
                    message.chat.id,
                    poll_msg_id,
                    delay_seconds=15,
                ),
                name="poll-auto-delete",
                logger=logger,
            )
            return
        except Exception:
            pass

    # Если исходное сообщение недоступно для редактирования — отправляем отдельное
    try:
        sent = await message.answer("спасибо за ответ")
        spawn_background_task(
            _auto_delete_message(
                message.bot,
                message.chat.id,
                sent.message_id,
                delay_seconds=15,
            ),
            name="poll-auto-delete",
            logger=logger,
        )
    except Exception as exc:
        logger.debug("[POLL] answer error: %s", exc)


@router.callback_query(F.data.startswith("dev_ack:"))
async def on_device_ack(callback: CallbackQuery):
    """Пользователь подтвердил, что устройство его."""
    await callback.answer("устройство подтверждено")
    with contextlib.suppress(Exception):
        await callback.message.edit_text("устройство подтверждено.", reply_markup=None)


@router.callback_query(F.data.startswith("dev_block:"))
async def on_device_block(callback: CallbackQuery):
    """Пользователь решил отключить/заблокировать устройство."""
    parts = callback.data.split(":")
    if len(parts) >= 2 and parts[1].isdigit():
        device_id = int(parts[1])
        await Database.block_happ_device(callback.from_user.id, device_id)
    await callback.answer("устройство отключено")
    with contextlib.suppress(Exception):
        await callback.message.edit_text("устройство отключено.", reply_markup=None)


@router.callback_query(F.data.startswith("dev_keep:"))
async def on_device_keep(callback: CallbackQuery):
    """Пользователь решил оставить устройство в списке."""
    await callback.answer("устройство оставлено активным")
    with contextlib.suppress(Exception):
        await callback.message.edit_text("устройство оставлено активным.", reply_markup=None)

