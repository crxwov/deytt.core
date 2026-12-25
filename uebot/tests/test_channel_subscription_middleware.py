from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from middlewares import channel_subscription_middleware as channel
from middlewares.rate_limit_middleware import RateLimitMiddleware


class FakeMessage:
    def __init__(self, user_id: int = 101, text: str | None = None):
        self.chat = SimpleNamespace(id=user_id, type="private")
        self.from_user = SimpleNamespace(id=user_id)
        self.text = text


class FakeCallback:
    def __init__(self, data: str, user_id: int = 101):
        self.data = data
        self.id = "callback-id"
        self.message = SimpleNamespace(
            chat=SimpleNamespace(id=user_id, type="private")
        )
        self.from_user = SimpleNamespace(id=user_id)


class FakeObserver:
    def __init__(self):
        self.outer_middlewares = []
        self.middlewares = []

    def outer_middleware(self, middleware):
        self.outer_middlewares.append(middleware)

    def middleware(self, middleware):
        self.middlewares.append(middleware)


class FakeDispatcher:
    def __init__(self):
        self.message = FakeObserver()
        self.callback_query = FakeObserver()


@pytest.fixture(autouse=True)
def fake_message_type(monkeypatch):
    monkeypatch.setattr(channel, "Message", FakeMessage)
    monkeypatch.setattr(channel, "CallbackQuery", FakeCallback)


@pytest.mark.asyncio
async def test_non_member_is_gated_before_handler(monkeypatch):
    bot = SimpleNamespace(
        get_chat_member=AsyncMock(return_value=SimpleNamespace(status="left"))
    )
    send = AsyncMock()
    monkeypatch.setattr(channel.MessageManager, "send_or_edit", send)
    monkeypatch.setattr(channel.Database, "get_channel_membership_check", AsyncMock(return_value=None))
    saved = AsyncMock()
    monkeypatch.setattr(channel.Database, "set_channel_membership_check", saved)
    handler = AsyncMock()

    result = await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeMessage(), {})

    assert result is None
    handler.assert_not_awaited()
    send.assert_awaited_once()
    saved.assert_awaited_once_with(101, False)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["/start", "/start ref_42", "/start@deyttbot ref_42"])
async def test_start_deep_link_reaches_auth_before_channel_gate(monkeypatch, text):
    bot = SimpleNamespace(get_chat_member=AsyncMock())
    handler = AsyncMock(return_value="started")
    monkeypatch.setattr(channel.Database, "get_channel_membership_check", AsyncMock())

    result = await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeMessage(text=text), {})

    assert result == "started"
    handler.assert_awaited_once()
    bot.get_chat_member.assert_not_awaited()


@pytest.mark.asyncio
async def test_member_reaches_handler(monkeypatch):
    bot = SimpleNamespace(
        get_chat_member=AsyncMock(return_value=SimpleNamespace(status="member"))
    )
    handler = AsyncMock(return_value="allowed")
    monkeypatch.setattr(
        channel.Database, "get_channel_membership_check", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        channel.Database, "set_channel_membership_check", AsyncMock()
    )

    result = await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeMessage(), {})

    assert result == "allowed"
    handler.assert_awaited_once()


@pytest.mark.asyncio
async def test_confirmed_member_is_not_checked_again(monkeypatch):
    bot = SimpleNamespace(get_chat_member=AsyncMock())
    monkeypatch.setattr(channel.Database, "get_channel_membership_check", AsyncMock(return_value=True))
    handler = AsyncMock(return_value="allowed")

    result = await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeMessage(), {})

    assert result == "allowed"
    bot.get_chat_member.assert_not_awaited()


@pytest.mark.asyncio
async def test_cached_non_member_is_not_checked_again(monkeypatch):
    bot = SimpleNamespace(get_chat_member=AsyncMock())
    send = AsyncMock()
    monkeypatch.setattr(channel.MessageManager, "send_or_edit", send)
    monkeypatch.setattr(channel.Database, "get_channel_membership_check", AsyncMock(return_value=False))
    handler = AsyncMock()

    await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeMessage(), {})

    handler.assert_not_awaited()
    bot.get_chat_member.assert_not_awaited()
    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_stale_membership_is_refreshed(monkeypatch):
    bot = SimpleNamespace(
        get_chat_member=AsyncMock(return_value=SimpleNamespace(status="member"))
    )
    monkeypatch.setattr(channel.MessageManager, "send_or_edit", AsyncMock())
    monkeypatch.setattr(
        channel.Database, "get_channel_membership_check", AsyncMock(return_value=None)
    )
    saved = AsyncMock()
    monkeypatch.setattr(channel.Database, "set_channel_membership_check", saved)
    handler = AsyncMock(return_value="allowed")

    result = await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeMessage(), {})

    assert result == "allowed"
    bot.get_chat_member.assert_awaited_once_with("@channel", 101)
    saved.assert_awaited_once_with(101, True)


@pytest.mark.asyncio
async def test_check_button_refreshes_cached_non_member(monkeypatch):
    bot = SimpleNamespace(
        get_chat_member=AsyncMock(return_value=SimpleNamespace(status="member")),
        answer_callback_query=AsyncMock(),
    )
    monkeypatch.setattr(channel.Database, "get_channel_membership_check", AsyncMock(return_value=False))
    saved = AsyncMock()
    monkeypatch.setattr(channel.Database, "set_channel_membership_check", saved)
    handler = AsyncMock(return_value="allowed")

    result = await channel.RequiredChannelMiddleware(
        bot, "@channel", "https://t.me/channel"
    )(handler, FakeCallback(channel.REQUIRED_CHANNEL_CHECK_CALLBACK), {})

    assert result == "allowed"
    bot.get_chat_member.assert_awaited_once_with("@channel", 101)
    saved.assert_awaited_once_with(101, True)


def test_registration_uses_outer_middleware_for_messages_and_callbacks():
    dp = FakeDispatcher()
    bot = SimpleNamespace()

    middleware = channel.register_required_channel_middleware(
        dp, bot, "@channel", "https://t.me/channel"
    )

    assert dp.message.outer_middlewares == [middleware]
    assert dp.callback_query.outer_middlewares == [middleware]


def test_rate_limit_registration_covers_messages_and_callbacks():
    from bot import register_rate_limit_middleware

    dp = FakeDispatcher()

    middleware = register_rate_limit_middleware(dp)

    assert dp.message.middlewares == [middleware]
    assert dp.callback_query.middlewares == [middleware]


def test_rate_limit_allows_normal_navigation_but_still_blocks_spam():
    middleware = RateLimitMiddleware(max_per_minute=60)

    assert all(middleware._is_allowed(101) for _ in range(60))
    assert middleware._is_allowed(101) is False


@pytest.mark.parametrize("channel_id, channel_url", [("", "https://t.me/channel"), ("@channel", "")])
def test_required_channel_config_cannot_be_empty(channel_id, channel_url):
    with pytest.raises(RuntimeError):
        channel.validate_required_channel_config(channel_id, channel_url)
