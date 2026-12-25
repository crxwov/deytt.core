import asyncio
from types import SimpleNamespace

from handlers._support.group import handle_group_messages


def test_support_group_reply_is_saved_after_the_existing_user_delivery():
    events = []

    class Database:
        @staticmethod
        async def get_open_ticket(tg_id):
            events.append(("lookup", tg_id))
            return {"id": 77}

        @staticmethod
        async def append_ticket_message(ticket_id, tg_id, sender, text):
            events.append(("save", ticket_id, tg_id, sender, text))
            return True

    class MessageManager:
        @staticmethod
        async def send_or_edit(*args, **kwargs):
            events.append(("deliver", args[1], kwargs["parse_mode"]))

    async def get_user_lang(tg_id):
        return "ru"

    async def react(value):
        events.append(("react", value[0]["emoji"]))

    deps = SimpleNamespace(
        Database=Database,
        MessageManager=MessageManager,
        _get_user_lang=get_user_lang,
        close_ticket_kb=lambda lang: "close",
        logger=SimpleNamespace(info=lambda *args: None, warning=lambda *args: None,
                               error=lambda *args: None),
    )
    message = SimpleNamespace(
        reply_to_message=SimpleNamespace(text="🎫 [тикет] @user | id: 123"),
        text="The route is working now.",
        caption=None,
        bot=object(),
        react=react,
    )

    asyncio.run(handle_group_messages(message, deps=deps))

    assert events[0] == ("lookup", 123)
    assert events[1] == ("deliver", 123, "HTML")
    assert ("save", 77, 123, "support", "The route is working now.") in events
