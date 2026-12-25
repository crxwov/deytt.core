# -*- coding: utf-8 -*-
"""Тесты для новой системы взаимодействия и уведомлений бота deytt./vpn."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import CallbackQuery, Chat, Message, User

from _database.notifications import NotificationsMixin
from _database.referrals import ReferralsMixin
from handlers.poll import (
    PollState,
    get_poll_country_kb,
    get_poll_proto_kb,
    get_poll_rating_kb,
    on_poll_comment_text,
    on_poll_country,
    on_poll_protocol,
    on_poll_rate,
    on_poll_skip,
)
from services.notifications import (
    check_and_notify_expirations,
    check_and_notify_inactive_devices,
    check_and_notify_new_devices,
)
from services.update_broadcaster import build_update_keyboard


def _make_user(tg_id: int = 12345, username: str = "testuser"):
    return User(id=tg_id, is_bot=False, first_name="Test", username=username)


def _make_chat(chat_id: int = 12345):
    return Chat(id=chat_id, type="private")


def _make_message(text: str = "", chat_id: int = 12345, user_id: int = 12345, message_id: int = 101):
    msg = MagicMock(spec=Message)
    msg.message_id = message_id
    msg.text = text
    msg.from_user = _make_user(user_id)
    msg.chat = _make_chat(chat_id)
    msg.bot = MagicMock()
    msg.bot.send_message = AsyncMock()
    msg.bot.edit_message_text = AsyncMock()
    msg.bot.delete_message = AsyncMock()
    msg.edit_text = AsyncMock()
    msg.answer = AsyncMock()
    msg.delete = AsyncMock()
    return msg


def _make_callback(data: str, message: Message, user_id: int = 12345):
    cb = MagicMock(spec=CallbackQuery)
    cb.data = data
    cb.from_user = _make_user(user_id)
    cb.message = message
    cb.bot = message.bot
    cb.answer = AsyncMock()
    return cb


@pytest.mark.asyncio
async def test_broadcast_keyboard_platform_resolution():
    """Проверка таргетинга кнопок обновления приложения."""
    apk = "https://deytt.space/apk"
    win = "https://deytt.space/win"

    # 1. Android только
    kb_android = build_update_keyboard({"android"}, apk, win)
    assert kb_android is not None
    assert len(kb_android.inline_keyboard) == 1
    assert kb_android.inline_keyboard[0][0].text == "скачать apk"
    assert kb_android.inline_keyboard[0][0].url == apk

    # 2. Windows только
    kb_win = build_update_keyboard({"windows"}, apk, win)
    assert kb_win is not None
    assert len(kb_win.inline_keyboard) == 1
    assert kb_win.inline_keyboard[0][0].text == "скачать для windows"
    assert kb_win.inline_keyboard[0][0].url == win

    # 3. Оба устройства
    kb_both = build_update_keyboard({"android", "windows"}, apk, win)
    assert kb_both is not None
    assert len(kb_both.inline_keyboard) == 2
    texts = [row[0].text for row in kb_both.inline_keyboard]
    assert "скачать apk" in texts
    assert "скачать для windows" in texts

    # 4. Нет устройств (новый пользователь) — показывает обе
    kb_empty = build_update_keyboard(set(), apk, win)
    assert kb_empty is not None
    assert len(kb_empty.inline_keyboard) == 2


@pytest.mark.asyncio
async def test_referral_10_percent_discount_on_payment():
    """Проверка начисления 10% скидки рефереру при оплате приглашенного."""
    class FakeDatabase(ReferralsMixin):
        _pool = MagicMock()

    mock_conn = MagicMock()
    mock_conn.fetchrow = AsyncMock(return_value={"inviter_tg_id": 99999})
    mock_conn.execute = AsyncMock()

    class FakeAcquire:
        async def __aenter__(self):
            return mock_conn
        async def __aexit__(self, *args):
            pass

    class FakeTransaction:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass

    mock_conn.transaction = MagicMock(return_value=FakeTransaction())
    FakeDatabase._pool.acquire = MagicMock(return_value=FakeAcquire())

    inviter_id = await FakeDatabase.reward_referral_on_payment(invitee_tg_id=12345, discount_percent=10)
    assert inviter_id == 99999

    # Проверяем, что в базу ушел запрос на установку 10% скидки
    calls = mock_conn.execute.call_args_list
    assert len(calls) == 1
    query, target_tg, percent = calls[0][0]
    assert "promo_discount_percent" in query
    assert target_tg == 99999
    assert percent == 10


@pytest.mark.asyncio
async def test_poll_rate_high_score_completes_immediately(monkeypatch):
    """Оценка 10 сразу завершает опрос, пишет 'спасибо за ответ' и планирует удаление."""
    recorded = []
    async def mock_record(tg_id, rating, country, protocol, comment):
        recorded.append({"tg_id": tg_id, "rating": rating})
        return 1

    monkeypatch.setattr("handlers.poll.Database.record_quality_feedback", mock_record)
    # Перехватываем планирование удаления
    deleted_calls = []
    async def mock_auto_delete(bot, chat_id, message_id, delay_seconds=15):
        deleted_calls.append((chat_id, message_id, delay_seconds))

    monkeypatch.setattr("handlers.poll._auto_delete_message", mock_auto_delete)

    msg = _make_message("оцените соединение на этой неделе.", chat_id=777, message_id=888)
    cb = _make_callback("poll_rate:10", msg, user_id=777)
    storage = MemoryStorage()
    fsm = FSMContext(storage, StorageKey(bot_id=1, chat_id=777, user_id=777))

    await on_poll_rate(cb, fsm)

    assert len(recorded) == 1
    assert recorded[0]["rating"] == 10
    msg.edit_text.assert_awaited_once_with("спасибо за ответ", reply_markup=None)


@pytest.mark.asyncio
async def test_poll_rate_low_score_drill_down_and_comment(monkeypatch):
    """Оценка 5 ведет по цепочке: локация -> протокол -> комментарий -> 'спасибо за ответ'."""
    recorded = []
    async def mock_record(tg_id, rating, country, protocol, comment):
        recorded.append({
            "tg_id": tg_id, "rating": rating, "country": country,
            "protocol": protocol, "comment": comment,
        })
        return 2

    monkeypatch.setattr("handlers.poll.Database.record_quality_feedback", mock_record)
    monkeypatch.setattr("handlers.poll._auto_delete_message", AsyncMock())

    storage = MemoryStorage()
    fsm = FSMContext(storage, StorageKey(bot_id=1, chat_id=777, user_id=777))

    # 1. Оценка 5
    msg = _make_message("оцените соединение на этой неделе.", chat_id=777, message_id=888)
    cb = _make_callback("poll_rate:5", msg, user_id=777)
    await on_poll_rate(cb, fsm)
    msg.edit_text.assert_awaited_with("что именно работало нестабильно?", reply_markup=get_poll_country_kb(5))

    # 2. Выбор локации nl
    cb_geo = _make_callback("poll_geo:5:nl", msg, user_id=777)
    await on_poll_country(cb_geo)
    msg.edit_text.assert_awaited_with("какой протокол или обход?", reply_markup=get_poll_proto_kb(5, "nl"))

    # 3. Выбор протокола hysteria
    cb_proto = _make_callback("poll_proto:5:nl:hysteria", msg, user_id=777)
    await on_poll_protocol(cb_proto, fsm)
    current_state = await fsm.get_state()
    assert current_state == PollState.waiting_for_comment.state

    # 4. Пользователь присылает текстовый комментарий
    comment_msg = _make_message("вечером падал пинг", chat_id=777, message_id=889)
    comment_msg.bot = msg.bot
    await on_poll_comment_text(comment_msg, fsm)

    # Проверяем запись в БД
    assert len(recorded) == 1
    assert recorded[0]["rating"] == 5
    assert recorded[0]["country"] == "nl"
    assert recorded[0]["protocol"] == "hysteria"
    assert recorded[0]["comment"] == "вечером падал пинг"
    # Сообщение отредактировано на "спасибо за ответ"
    msg.bot.edit_message_text.assert_awaited_once_with(
        "спасибо за ответ",
        chat_id=777,
        message_id=888,
        reply_markup=None,
    )
    # Сообщение пользователя удалено
    comment_msg.delete.assert_awaited_once()


@pytest.mark.asyncio
async def test_check_and_notify_new_devices(monkeypatch):
    """Проверка алерта о подключении нового устройства."""
    monkeypatch.setattr(
        "services.notifications.Database.get_new_happ_devices_for_alert",
        AsyncMock(return_value=[{
            "id": 1,
            "tg_id": 555,
            "hwid": "hwid-abc-123",
            "device_model": "iPhone 15 Pro",
            "subscription_device_limit": 3,
            "subscription_unlimited_devices": False,
        }]),
    )
    monkeypatch.setattr(
        "services.notifications.Database.fetchrow",
        AsyncMock(return_value={"active_count": 2}),
    )
    recorded_notifs = []
    async def mock_record(tg_id, notif_type, key):
        recorded_notifs.append((tg_id, notif_type, key))
        return True
    monkeypatch.setattr("services.notifications.Database.record_notification", mock_record)

    fake_bot = MagicMock()
    fake_bot.send_message = AsyncMock()

    sent = await check_and_notify_new_devices(fake_bot)
    assert sent == 1
    fake_bot.send_message.assert_awaited_once()
    sent_text = fake_bot.send_message.call_args[0][1]
    assert "подключено новое устройство: Happ · iPhone 15 Pro. занято 2 из 3 устройств." in sent_text
    assert ("555", "new_device", "hwid-abc-123") in [(str(r[0]), r[1], r[2]) for r in recorded_notifs]


@pytest.mark.asyncio
async def test_check_and_notify_inactive_devices(monkeypatch):
    """Проверка предложения отключить устройство, не активное 30 дней."""
    monkeypatch.setattr(
        "services.notifications.Database.get_inactive_happ_devices_for_alert",
        AsyncMock(return_value=[{
            "id": 12,
            "tg_id": 666,
            "hwid": "hwid-old-pad",
            "device_model": "iPad Air",
        }]),
    )
    recorded_notifs = []
    async def mock_record(tg_id, notif_type, key):
        recorded_notifs.append((tg_id, notif_type, key))
        return True
    monkeypatch.setattr("services.notifications.Database.record_notification", mock_record)

    fake_bot = MagicMock()
    fake_bot.send_message = AsyncMock()

    sent = await check_and_notify_inactive_devices(fake_bot)
    assert sent == 1
    fake_bot.send_message.assert_awaited_once()
    sent_text = fake_bot.send_message.call_args[0][1]
    assert "устройство iPad Air не выходило в сеть больше 30 дней. отключить его, чтобы освободить слот?" in sent_text


@pytest.mark.asyncio
async def test_check_and_notify_expirations(monkeypatch):
    """Проверка отправки напоминаний об окончании подписки и триала."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    mock_candidates = [
        {
            "tg_id": 101,
            "access_type": "premium",
            "subscription_expires_at": now + timedelta(hours=72),
        },
        {
            "tg_id": 102,
            "access_type": "premium",
            "subscription_expires_at": now + timedelta(hours=24),
        },
        {
            "tg_id": 103,
            "access_type": "trial",
            "subscription_expires_at": now + timedelta(hours=3),
        },
    ]
    monkeypatch.setattr(
        "services.notifications.Database.get_users_for_expiration_alerts",
        AsyncMock(return_value=mock_candidates),
    )
    monkeypatch.setattr(
        "services.notifications.Database.was_notification_sent",
        AsyncMock(return_value=False),
    )
    recorded = []
    async def mock_record(tg_id, notif_type, key):
        recorded.append((tg_id, notif_type))
        return True
    monkeypatch.setattr("services.notifications.Database.record_notification", mock_record)

    fake_bot = MagicMock()
    fake_bot.send_message = AsyncMock()

    sent = await check_and_notify_expirations(fake_bot)
    assert sent == 3
    messages = [call[0][1] for call in fake_bot.send_message.call_args_list]
    assert "подписка закончится через 3 дня." in messages
    assert "подписка заканчивается завтра." in messages
    assert "до конца пробного периода осталось 3 часа." in messages


@pytest.mark.asyncio
async def test_trial_1_day_does_not_send_24h_alert_immediately(monkeypatch):
    """Свежеактивированный 1-дневный триал не спамит 'закончится через 24 часа'."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    mock_candidates = [
        {
            "tg_id": 201,
            "access_type": "trial",
            "subscription_expires_at": now + timedelta(hours=24),
            "trial_used_at": now,  # только что активирован
        },
        {
            "tg_id": 202,
            "access_type": "trial",
            "subscription_expires_at": now + timedelta(hours=24),
            "trial_used_at": now - timedelta(days=2),  # длительный триал, активирован 2 дня назад
        },
    ]
    monkeypatch.setattr(
        "services.notifications.Database.get_users_for_expiration_alerts",
        AsyncMock(return_value=mock_candidates),
    )
    monkeypatch.setattr(
        "services.notifications.Database.was_notification_sent",
        AsyncMock(return_value=False),
    )
    recorded = []
    async def mock_record(tg_id, notif_type, key):
        recorded.append((tg_id, notif_type))
        return True
    monkeypatch.setattr("services.notifications.Database.record_notification", mock_record)

    fake_bot = MagicMock()
    fake_bot.send_message = AsyncMock()

    sent = await check_and_notify_expirations(fake_bot)
    assert sent == 1
    assert recorded == [(202, "trial_exp_24h")]
    messages = [call[0][1] for call in fake_bot.send_message.call_args_list]
    assert "пробный период закончится через 24 часа. продлить доступ можно в меню." in messages


@pytest.mark.asyncio
async def test_cmd_start_activates_1_day_trial_for_new_user(monkeypatch):
    """Команда /start выдает стартовый бонус на 1 день с корректным текстом."""
    from handlers._auth import start

    activated_trials = []
    async def mock_activate_trial(tg_id, days):
        activated_trials.append((tg_id, days))
        return True

    monkeypatch.setattr(start.Database, "get_user", AsyncMock(return_value={"lang": "ru", "access_type": None, "trial_used_at": None}))
    monkeypatch.setattr(start.Database, "is_blocked", AsyncMock(return_value=False))
    monkeypatch.setattr(start.Database, "ensure_sales_user", AsyncMock())
    monkeypatch.setattr(start.Database, "reward_referral_on_join", AsyncMock(return_value=None))
    monkeypatch.setattr(start.Database, "activate_trial", mock_activate_trial)
    monkeypatch.setattr(start.Database, "mark_onboarding_completed", AsyncMock())
    monkeypatch.setattr(start.Database, "log_action", AsyncMock())
    monkeypatch.setattr(start, "show_main_menu", AsyncMock())
    monkeypatch.setattr(start, "_send_mobile_pair_code", AsyncMock())
    monkeypatch.setattr(start, "ensure_required_channel_member", AsyncMock(return_value=True))

    message = _make_message("/start", chat_id=777, user_id=777)
    state = MagicMock()
    state.clear = AsyncMock()

    await start.cmd_start(message, state)

    assert activated_trials == [(777, 1)]
    calls = message.bot.send_message.call_args_list
    assert len(calls) == 1
    sent_text = calls[0][0][1]
    assert "вам подключен пробный период на 1 день. приятного пользования." in sent_text


@pytest.mark.asyncio
async def test_cmd_start_blocks_trial_and_menu_when_not_subscribed(monkeypatch):
    """Неподписанный юзер на /start не получает триал и главное меню."""
    from handlers._auth import start

    activate = AsyncMock(return_value=True)
    reward = AsyncMock(return_value=None)
    show = AsyncMock()
    mark = AsyncMock()
    ensure = AsyncMock()

    monkeypatch.setattr(start.Database, "get_user", AsyncMock(return_value={"lang": "ru", "access_type": None, "trial_used_at": None}))
    monkeypatch.setattr(start.Database, "is_blocked", AsyncMock(return_value=False))
    monkeypatch.setattr(start.Database, "ensure_sales_user", ensure)
    monkeypatch.setattr(start.Database, "reward_referral_on_join", reward)
    monkeypatch.setattr(start.Database, "activate_trial", activate)
    monkeypatch.setattr(start.Database, "mark_onboarding_completed", mark)
    monkeypatch.setattr(start.Database, "log_action", AsyncMock())
    monkeypatch.setattr(start, "show_main_menu", show)
    monkeypatch.setattr(start, "_send_mobile_pair_code", AsyncMock())
    monkeypatch.setattr(start, "ensure_required_channel_member", AsyncMock(return_value=False))

    message = _make_message("/start ref_42", chat_id=778, user_id=778)
    state = MagicMock()
    state.clear = AsyncMock()

    await start.cmd_start(message, state)

    ensure.assert_awaited_once()
    reward.assert_not_awaited()
    activate.assert_not_awaited()
    mark.assert_not_awaited()
    show.assert_not_awaited()


