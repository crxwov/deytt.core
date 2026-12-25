import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from aiogram.types import CallbackQuery, Chat, Message, User

from handlers import telegram_operations as panel


def sample():
    return {
        "routes": [{"id": "edge-ru", "label": "ru <vpn>", "state": "error", "incident": "closed"}],
        "ticket_count": 1,
        "tickets": [{"id": 42}],
        "interval_seconds": 30,
    }


def test_closed_incident_leaves_the_route_red_and_can_be_reopened():
    data = sample()
    home, _ = panel.render(data)
    details, keyboard = panel.render(data, "route", route=data["routes"][0])
    assert "0/1" in home and "<b>0</b> открыто" in home
    assert "🔴 ru &lt;vpn&gt;" in details and "закрыт" in details
    assert any(button.text == "переоткрыть" for row in keyboard.inline_keyboard for button in row)


def test_only_owner_in_the_report_group_can_change_settings(monkeypatch):
    monkeypatch.setattr(panel, "CHAT_ID", -100123)
    monkeypatch.setattr(panel, "ADMIN_TG_ID", 123)
    request = AsyncMock(side_effect=[sample(), {"seconds": 60}])
    monkeypatch.setattr(panel, "_request", request)
    answer, edit = AsyncMock(), AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    monkeypatch.setattr(panel, "_edit", edit)

    def event(chat, actor):
        return CallbackQuery(
            id="query", chat_instance="group", data="ops:interval:60",
            from_user=User(id=actor, is_bot=False, first_name="owner"),
            message=Message(message_id=7, date=datetime.now(timezone.utc),
                            chat=Chat(id=chat, type="supergroup")),
        )

    asyncio.run(panel.control_panel(event(-100123, 456)))
    asyncio.run(panel.control_panel(event(-100456, 123)))
    request.assert_not_called()
    asyncio.run(panel.control_panel(event(-100123, 123)))
    request.assert_awaited_with("POST", panel.PATH + "/interval", json_body={"seconds": 60})
    assert "60 с" in edit.await_args.args[1]
