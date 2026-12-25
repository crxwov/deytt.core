"""Тесты для фильтров и логики привязки Gmail в Telegram-боте."""

import pytest
from unittest.mock import AsyncMock, MagicMock
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey

from handlers._menu.settings import (
    LinkGmailState,
    EmailInputFilter,
    CodeInputFilter,
)


@pytest.fixture
def fsm_context():
    storage = MemoryStorage()
    key = StorageKey(bot_id=123, chat_id=101, user_id=101)
    return FSMContext(storage=storage, key=key)


def _make_msg(text: str, chat_type: str = "private", user_id: int = 101):
    msg = MagicMock()
    msg.text = text
    msg.chat.type = chat_type
    msg.from_user.id = user_id
    return msg


@pytest.mark.asyncio
async def test_email_input_filter_matches_in_state(fsm_context):
    filt = EmailInputFilter()
    await fsm_context.set_state(LinkGmailState.waiting_for_email)

    # В состоянии waiting_for_email любой текст (даже с опечаткой) пропускается в обработчик
    msg1 = _make_msg("invalid-email")
    assert await filt(msg1, fsm_context) is True

    msg2 = _make_msg("test@gmail.com")
    assert await filt(msg2, fsm_context) is True


@pytest.mark.asyncio
async def test_email_input_filter_matches_valid_email_when_state_is_none(fsm_context):
    filt = EmailInputFilter()
    await fsm_context.clear()

    # Состояние None (например, после рестарта бота)
    # Валидный email должен подхватываться!
    msg = _make_msg("user@example.com")
    assert await filt(msg, fsm_context) is True

    # Произвольный текст при state=None НЕ должен перехватываться
    msg_other = _make_msg("привет как дела")
    assert await filt(msg_other, fsm_context) is False

    # Команды НЕ должны перехватываться
    msg_cmd = _make_msg("/start")
    assert await filt(msg_cmd, fsm_context) is False


@pytest.mark.asyncio
async def test_code_input_filter_matches_in_state(fsm_context):
    filt = CodeInputFilter()
    await fsm_context.set_state(LinkGmailState.waiting_for_code)

    msg = _make_msg("123456")
    assert await filt(msg, fsm_context) is True


@pytest.mark.asyncio
async def test_code_input_filter_ignores_in_unrelated_state(fsm_context):
    filt = CodeInputFilter()
    await fsm_context.set_state("UnrelatedState:waiting")

    msg = _make_msg("123456")
    assert await filt(msg, fsm_context) is False
