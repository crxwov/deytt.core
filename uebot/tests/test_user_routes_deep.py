"""Functional route tests below the compatibility facades."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from handlers import keys, support
from handlers._keys import callbacks as key_callbacks
from handlers._keys import reset as key_reset
from handlers._support import survey, tickets


class Callback:
    def __init__(self, data="menu_keys"):
        self.data = data
        self.from_user = SimpleNamespace(id=101, username="buyer")
        self.message = SimpleNamespace(
            chat=SimpleNamespace(id=101), edit_reply_markup=AsyncMock(),
        )
        self.bot = SimpleNamespace(send_message=AsyncMock())
        self.answer = AsyncMock()


class State:
    def __init__(self, data=None):
        self.data = data or {}
        self.set_state = AsyncMock()
        self.clear = AsyncMock()

    async def update_data(self, **values):
        self.data.update(values)

    async def get_data(self):
        return dict(self.data)


@pytest.mark.asyncio
async def test_keys_section_renders_empty_and_populated_states(monkeypatch):
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", send)
    monkeypatch.setattr(
        keys.Database, "get_user_clients",
        AsyncMock(side_effect=[[], [{"type": "hysteria"}]]),
    )

    await key_callbacks.show_keys_section(SimpleNamespace(), 101, 101, "ru", deps=keys)
    assert send.await_args.kwargs["banner_name"] == "keys"
    assert send.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "keys_generate"

    await key_callbacks.show_keys_section(SimpleNamespace(), 101, 101, "ru", deps=keys)
    callbacks = [
        button.callback_data for row in send.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert "keys_manage_hysteria" in callbacks


@pytest.mark.asyncio
async def test_protocol_management_recovers_missing_links(monkeypatch):
    callback = Callback()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_main_key_subscription", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", send)
    monkeypatch.setattr(keys.Database, "get_client_by_type", AsyncMock(return_value=None))
    monkeypatch.setattr(keys.Database, "get_user_clients", AsyncMock(return_value=[
        {
            "id": 1,
            "type": "wireguard",
            "config": "[Peer]\nEndpoint = vpn.example.com:51820",
        }
    ]))
    monkeypatch.setattr(keys, "_ensure_awg15_config", AsyncMock())
    monkeypatch.setattr(keys.Database, "get_sub_token", AsyncMock(side_effect=["token", None]))
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", AsyncMock(return_value="fresh"))
    monkeypatch.setattr(keys, "_subscription_display_name", AsyncMock(return_value="deytt./pro"))
    monkeypatch.setattr(keys, "_amnezia_import_links", AsyncMock(return_value=(
        "https://deytt.space/amnezia/token/fresh?version=15", [],
    )))

    await key_callbacks.manage_hysteria(callback, deps=keys)
    hysteria_text = send.await_args.args[2]
    assert "твой ключ:\n<pre>" in hysteria_text
    assert "/sub/token/token</pre>" in hysteria_text
    hysteria_markup = send.await_args.kwargs["reply_markup"]
    hysteria_callbacks = [
        button.callback_data for row in hysteria_markup.inline_keyboard
        for button in row if button.callback_data
    ]
    assert "keys_who_connected" not in hysteria_callbacks
    assert any(button.url and "/sub/token/token" in button.url
               for row in hysteria_markup.inline_keyboard for button in row)

    await key_callbacks.manage_awg(callback, deps=keys)
    awg_markup = send.await_args.kwargs["reply_markup"]
    assert any(button.url and "/amnezia/token/fresh" in button.url and "version=15" in button.url
               for row in awg_markup.inline_keyboard for button in row)
    keys.Database.regenerate_sub_token.assert_awaited_once_with(101)


@pytest.mark.asyncio
async def test_create_keys_creates_both_protocols_and_returns_to_section(monkeypatch):
    callback = Callback("keys_generate")
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_active_subscription", AsyncMock(return_value=True))
    monkeypatch.setattr(keys, "get_tips", lambda _: [])
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    monkeypatch.setattr(keys.Database, "get_sub_token", AsyncMock(return_value=None))
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", AsyncMock(return_value="new-token"))
    monkeypatch.setattr(keys.Database, "get_client_by_type", AsyncMock(return_value=None))
    monkeypatch.setattr(keys.Database, "create_client", AsyncMock())
    monkeypatch.setattr(keys.Database, "log_action", AsyncMock())
    ensure15 = AsyncMock()
    ensure31 = AsyncMock()
    monkeypatch.setattr(keys, "_ensure_awg15_config", ensure15)
    monkeypatch.setattr(keys, "_ensure_awg31_configs", ensure31)
    show = AsyncMock()
    monkeypatch.setattr(keys, "_show_keys_section", show)

    await key_callbacks.create_keys(callback, deps=keys)

    config = keys.Database.create_client.await_args.kwargs["config"]
    assert json.loads(config)["sub_token"] == "new-token"
    ensure15.assert_awaited_once_with(101, username="buyer")
    ensure31.assert_awaited_once_with(101, username="buyer")
    show.assert_awaited_once_with(callback.bot, 101, 101, "ru")


@pytest.mark.asyncio
async def test_connected_devices_shows_only_quoted_happ_names(monkeypatch):
    callback = Callback("keys_who_connected")
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", send)
    live_stats = AsyncMock(side_effect=AssertionError("live stats must not be requested"))
    monkeypatch.setattr(keys, "_get_hysteria_connection_stats", live_stats)
    monkeypatch.setattr(keys.Database, "get_sub_token", AsyncMock(side_effect=[None, "token"]))

    await key_callbacks.who_connected(callback, deps=keys)
    assert "появятся после добавления подписки" in send.await_args.args[2]
    assert send.await_args.kwargs["reply_markup"].inline_keyboard[-1][0].callback_data == "back_keys"

    monkeypatch.setattr(keys.Database, "get_happ_devices", AsyncMock(return_value=[
        {
            "id": 1,
            "device_model": "archlinux_x86_64",
            "device_os": "Linux",
            "os_version": "unknown",
            "user_agent": "Happ/4.2.1",
            "last_seen": "13.09.2026 10:19",
            "hwid": "hidden-device-id",
        },
        {
            "id": 2,
            "device_model": "Nothing A001",
            "device_os": "Android",
            "os_version": "16",
            "user_agent": "Happ/4.3.0",
            "last_seen": "13.09.2026 09:10",
            "hwid": "another-hidden-id",
        },
    ]))
    await key_callbacks.who_connected(callback, deps=keys)
    text = send.await_args.args[2]
    buttons = [button for row in send.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
    assert "устройства happ" in text
    assert any("archlinux_x86_64" in button.text and button.callback_data == "happ_device:1" for button in buttons)
    assert any("Nothing A001" in button.text and button.callback_data == "happ_device:2" for button in buttons)
    assert "активных сессий в доступной серверной статистике нет" not in text
    assert "Linux" not in text
    assert "Happ/4.3.0" not in text
    assert "hidden-device-id" not in text
    live_stats.assert_not_awaited()
    keys.Database.get_happ_devices.assert_awaited_once_with(101)


@pytest.mark.asyncio
async def test_reset_all_keys_reissues_both_protocols(monkeypatch):
    callback = Callback("keys_reset_all_confirm")
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_main_key_subscription", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    monkeypatch.setattr(keys, "_remove_all_user_awg_peers", AsyncMock())
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", AsyncMock(return_value="fresh"))
    monkeypatch.setattr(keys.Database, "deactivate_user_clients", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.Database, "execute", AsyncMock())
    monkeypatch.setattr(keys.Database, "create_client", AsyncMock(return_value=1))
    monkeypatch.setattr(keys.Database, "log_action", AsyncMock())
    ensure15 = AsyncMock()
    ensure31 = AsyncMock()
    monkeypatch.setattr(keys, "_ensure_awg15_config", ensure15)
    monkeypatch.setattr(keys, "_ensure_awg31_configs", ensure31)

    await key_reset.reset_all_keys(callback, deps=keys)

    deactivated_types = [c.args[1] for c in keys.Database.deactivate_user_clients.await_args_list]
    assert deactivated_types == ["hysteria", "multi", "wireguard", "wireguard31"]
    ensure15.assert_not_awaited()
    ensure31.assert_awaited_once_with(101, username="buyer")
    keys.Database.log_action.assert_awaited_once_with(101, "keys_reset", "all")


@pytest.mark.asyncio
async def test_reset_all_keys_rejects_inactive_subscription_before_mutation(monkeypatch):
    callback = Callback("keys_reset_all_confirm")
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_main_key_subscription", AsyncMock(return_value=False))
    remove_peers = AsyncMock()
    monkeypatch.setattr(keys, "_remove_all_user_awg_peers", remove_peers)
    regenerate_token = AsyncMock()
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", regenerate_token)

    await key_reset.reset_all_keys(callback, deps=keys)

    remove_peers.assert_not_awaited()
    regenerate_token.assert_not_awaited()


@pytest.mark.parametrize("data", ["keys_reset_hysteria", "keys_reset_awg"])
@pytest.mark.asyncio
async def test_reset_single_protocol_preserves_the_other_one(monkeypatch, data):
    callback = Callback(data)
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(keys, "_require_main_key_subscription", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    monkeypatch.setattr(keys.Database, "regenerate_sub_token", AsyncMock(return_value="fresh"))
    monkeypatch.setattr(keys.Database, "deactivate_user_clients", AsyncMock(return_value=True))
    monkeypatch.setattr(keys.Database, "execute", AsyncMock())
    monkeypatch.setattr(keys.Database, "create_client", AsyncMock(return_value=1))
    monkeypatch.setattr(keys.Database, "log_action", AsyncMock())
    monkeypatch.setattr(keys.Database, "get_sub_token", AsyncMock(return_value="token"))
    monkeypatch.setattr(keys, "_remove_all_user_awg_peers", AsyncMock())
    monkeypatch.setattr(keys, "_ensure_awg15_config", AsyncMock())
    monkeypatch.setattr(keys.Database, "get_client_by_type", AsyncMock(return_value=None))
    monkeypatch.setattr(keys, "_subscription_display_name", AsyncMock(return_value="deytt./pro"))

    await key_reset.reset_single_protocol(callback, deps=keys)

    if data.endswith("hysteria"):
        deactivated_types = [c.args[1] for c in keys.Database.deactivate_user_clients.await_args_list]
        assert deactivated_types == ["hysteria", "multi"]
        keys.Database.log_action.assert_awaited_once()
    else:
        keys.Database.deactivate_user_clients.assert_not_awaited()
        keys.Database.log_action.assert_not_awaited()


@pytest.mark.asyncio
async def test_support_survey_walks_to_escaped_preview_and_creates_ticket(monkeypatch):
    callback = Callback("support_confirmed")
    state = State()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(support, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(support.MessageManager, "send_or_edit", send)
    monkeypatch.setattr(support.Database, "create_ticket", AsyncMock())

    await survey.support_confirmed(callback, state, deps=support)
    callback.data = "survey_proto_hysteria"
    await survey.survey_proto_choice(callback, state, deps=support)
    callback.data = "survey_server_used_all"
    await survey.process_survey_answer(callback, state, deps=support)
    callback.data = "survey_app_version_yes"
    await survey.process_survey_answer(callback, state, deps=support)

    message = SimpleNamespace(
        text="не работает <vpn>", from_user=callback.from_user,
        chat=callback.message.chat, bot=callback.bot, delete=AsyncMock(),
    )
    await survey.process_support_description(message, state, deps=support)
    assert "&lt;vpn&gt;" in send.await_args.args[2]

    await survey.send_support_survey(callback, state, deps=support)
    support.Database.create_ticket.assert_awaited_once()
    state.clear.assert_awaited_once()


@pytest.mark.asyncio
async def test_support_start_reuses_open_ticket_and_back_resets(monkeypatch):
    callback = Callback("menu_support")
    state = State({"survey_step": 2})
    monkeypatch.setattr(support, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(support.Database, "get_open_ticket", AsyncMock(return_value={
        "id": 7, "message_text": "payment pending",
    }))
    monkeypatch.setattr(support.MessageManager, "send_or_edit", AsyncMock(return_value=1))

    await survey.start_support_flow(callback, deps=support)
    assert "#7" in support.MessageManager.send_or_edit.await_args.args[2]

    callback.data = "survey_back_start"
    await survey.survey_back_to_start(callback, state, deps=support)
    assert state.data == {"survey_step": 0, "survey_answers": {}, "survey_protocol": None}


@pytest.mark.asyncio
async def test_ticket_flow_validates_details_sends_and_closes(monkeypatch):
    callback = Callback("ticket_cat_key_not_work")
    state = State()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(support, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(support.MessageManager, "send_or_edit", send)

    await tickets.start_ticket_flow(callback, deps=support)
    await tickets.ticket_select_category(callback, state, deps=support)
    callback.data = "ticket_proto_hysteria"
    await tickets.ticket_select_protocol(callback, state, deps=support)
    assert state.data["ticket_protocol"] == "hysteria"

    short = SimpleNamespace(
        text="short", from_user=callback.from_user, chat=callback.message.chat,
        bot=callback.bot, delete=AsyncMock(),
    )
    await tickets.process_ticket_details(short, state, deps=support)
    assert "минимум" in send.await_args.args[2]

    details = SimpleNamespace(
        text="ключ не работает <сегодня>", from_user=callback.from_user,
        chat=callback.message.chat, bot=callback.bot, delete=AsyncMock(),
    )
    await tickets.process_ticket_details(details, state, deps=support)
    assert "&lt;сегодня&gt;" in send.await_args.args[2]

    monkeypatch.setattr(support.Database, "get_recent_actions", AsyncMock(return_value=[]))
    monkeypatch.setattr(support.Database, "create_ticket", AsyncMock())
    await tickets.send_ticket(callback, state, deps=support)
    support.Database.create_ticket.assert_awaited_once()
    state.clear.assert_awaited_once()

    monkeypatch.setattr(support.Database, "get_open_ticket", AsyncMock(return_value={"id": 9}))
    monkeypatch.setattr(support.Database, "close_ticket", AsyncMock())
    await tickets.close_ticket(callback, state, deps=support)
    support.Database.close_ticket.assert_awaited_once_with(9)
