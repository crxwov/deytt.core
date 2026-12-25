import pytest
from unittest.mock import AsyncMock, MagicMock

from handlers import keys
from handlers._keys import callbacks as key_callbacks
from keyboards.keys import (
    device_icon,
    format_device_model_label,
    happ_device_detail_kb,
    happ_devices_kb,
)


class DummyCallback:
    def __init__(self, data: str, user_id: int = 12345):
        self.data = data
        self.from_user = MagicMock()
        self.from_user.id = user_id
        self.message = MagicMock()
        self.message.chat = MagicMock()
        self.message.chat.id = user_id
        self.bot = MagicMock()
        self.answer = AsyncMock()


def test_happ_device_detail_kb_layout_active():
    kb = happ_device_detail_kb(42, active=True, lang="ru")
    rows = kb.inline_keyboard
    assert len(rows) == 3
    # Row 1: Block
    assert rows[0][0].callback_data == "happ_device_block:42"
    assert "заблокировать" in rows[0][0].text
    # Row 2: Disconnect
    assert rows[1][0].callback_data == "happ_device_disconnect:42"
    assert "отключить" in rows[1][0].text
    # Row 3: Back
    assert rows[2][0].callback_data == "happ_devices_list"


def test_happ_device_detail_kb_layout_blocked():
    kb = happ_device_detail_kb(42, active=False, lang="ru")
    rows = kb.inline_keyboard
    assert len(rows) == 3
    # Row 1: Restore
    assert rows[0][0].callback_data == "happ_device_restore:42"
    assert "разблокировать" in rows[0][0].text
    # Row 2: Disconnect
    assert rows[1][0].callback_data == "happ_device_disconnect:42"
    assert "отключить" in rows[1][0].text
    # Row 3: Back
    assert rows[2][0].callback_data == "happ_devices_list"


def test_happ_devices_kb_shows_blocked_status_and_icon():
    devices = [
        {"id": 1, "device_model": "Phone A", "blocked_at": None},
        {"id": 2, "device_model": "Phone B", "blocked_at": "2026-11-06T10:00:00Z"},
    ]
    kb = happ_devices_kb(devices, lang="ru")
    rows = kb.inline_keyboard
    assert len(rows) == 3
    assert rows[0][0].callback_data == "happ_device:1"
    assert "📱" in rows[0][0].text
    assert "активно" in rows[0][0].text
    assert rows[1][0].callback_data == "happ_device:2"
    assert "⛔" in rows[1][0].text
    assert "заблокировано" in rows[1][0].text
    assert rows[2][0].callback_data == "back_keys"


def test_format_device_model_label_and_icon():
    win_conn = {"id": 10, "device_model": "", "device_os": "Windows", "user_agent": "deytt-connect/windows"}
    assert format_device_model_label(win_conn) == "./connect · Windows"
    assert device_icon(win_conn) == "💻"

    droid_conn = {"id": 11, "device_model": "SM-S928B", "device_os": "Android", "user_agent": "deytt-connect/0.11.170"}
    assert format_device_model_label(droid_conn) == "./connect · SM-S928B"
    assert device_icon(droid_conn) == "📱"

    happ_phone = {"id": 12, "device_model": "iPhone 11", "device_os": "iOS", "user_agent": "Happ/4.12.0/ios"}
    assert format_device_model_label(happ_phone) == "Happ · iPhone 11"
    assert device_icon(happ_phone) == "📱"

    happ_pc = {"id": 13, "device_model": "DESKTOP-123", "device_os": "Windows", "user_agent": "Happ/4.7.2/Windows"}
    assert format_device_model_label(happ_pc) == "Happ · DESKTOP-123"
    assert device_icon(happ_pc) == "💻"

    happ_pc_blocked = {"id": 14, "device_model": "DESKTOP-123", "device_os": "Windows", "blocked_at": "now"}
    assert device_icon(happ_pc_blocked) == "⛔"

    unknown = {"id": 15, "device_model": "", "device_os": "", "user_agent": "Happ/1.13.5"}
    assert format_device_model_label(unknown, lang="ru") == "устройство happ"
    assert device_icon(unknown) == "📱"


@pytest.mark.asyncio
async def test_block_device_callback(monkeypatch):
    cb = DummyCallback("happ_device_block:77")
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    mock_block = AsyncMock(return_value=True)
    monkeypatch.setattr(keys.Database, "block_happ_device", mock_block)
    mock_get = AsyncMock(return_value=[
        {"id": 77, "device_model": "Pixel 9", "device_os": "Android", "os_version": "15", "blocked_at": "now"}
    ])
    monkeypatch.setattr(keys.Database, "get_happ_devices", mock_get)
    send_mock = AsyncMock(return_value=1)
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", send_mock)

    await key_callbacks.block_device(cb, deps=keys)

    mock_block.assert_awaited_once_with(12345, 77)
    cb.answer.assert_awaited_once()
    assert send_mock.await_count == 1
    rendered_text = send_mock.await_args.args[2]
    assert "Pixel 9" in rendered_text
    assert "заблокировано" in rendered_text
    assert "блокировка применится при следующем обновлении" in rendered_text


@pytest.mark.asyncio
async def test_disconnect_device_callback(monkeypatch):
    cb = DummyCallback("happ_device_disconnect:77")
    monkeypatch.setattr(keys, "_get_user_lang", AsyncMock(return_value="ru"))
    mock_disconnect = AsyncMock(return_value=True)
    monkeypatch.setattr(keys.Database, "disconnect_happ_device", mock_disconnect)
    monkeypatch.setattr(keys.Database, "get_sub_token", AsyncMock(return_value="sub_token_123"))
    monkeypatch.setattr(keys.Database, "get_happ_devices", AsyncMock(return_value=[]))
    send_mock = AsyncMock(return_value=1)
    monkeypatch.setattr(keys.MessageManager, "send_or_edit", send_mock)

    await key_callbacks.disconnect_device(cb, deps=keys)

    mock_disconnect.assert_awaited_once_with(12345, 77)
    cb.answer.assert_awaited_once_with("устройство отключено. чтобы подключиться снова, обновите подписку в happ с этого устройства.", show_alert=True)
    assert send_mock.await_count == 1
    # Since devices list is empty now, shows registered_none
    rendered_text = send_mock.await_args.args[2]
    assert "подключённые устройства" in rendered_text
    assert "после следующего обновления" in rendered_text
