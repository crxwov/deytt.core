"""Регрессии политики одного актуального сообщения."""

import asyncio
from types import SimpleNamespace

import pytest

from utils.message_manager import MessageManager


class FakeBot:
    def __init__(self):
        self.calls = []
        self.next_id = 1

    async def delete_message(self, **kwargs):
        self.calls.append(("delete", kwargs))

    async def send_message(self, **kwargs):
        self.calls.append(("message", kwargs))
        message = SimpleNamespace(message_id=self.next_id)
        self.next_id += 1
        return message

    async def send_photo(self, **kwargs):
        self.calls.append(("photo", kwargs))
        message = SimpleNamespace(message_id=self.next_id)
        self.next_id += 1
        return message

    async def send_document(self, **kwargs):
        self.calls.append(("document", kwargs))
        message = SimpleNamespace(message_id=self.next_id)
        self.next_id += 1
        return message

    async def edit_message_text(self, **kwargs):
        self.calls.append(("edit_text", kwargs))

    async def edit_message_caption(self, **kwargs):
        self.calls.append(("edit_caption", kwargs))

    async def edit_message_media(self, **kwargs):
        self.calls.append(("edit_media", kwargs))


@pytest.fixture(autouse=True)
def reset_message_manager():
    MessageManager._last_messages.clear()
    MessageManager._last_message_kinds.clear()
    MessageManager._last_banner_names.clear()
    MessageManager._last_banner_themes.clear()
    MessageManager._companion_banner_ids.clear()
    MessageManager._render_versions.clear()
    MessageManager._user_themes.clear()
    MessageManager.set_banner_path("")


@pytest.mark.asyncio
async def test_replaces_previous_tracked_message():
    bot = FakeBot()

    first_id = await MessageManager.send_or_edit(bot, 42, "первое")
    second_id = await MessageManager.send_or_edit(bot, 42, "второе")

    assert (first_id, second_id) == (1, 1)
    assert bot.calls[1][0] == "edit_text"
    assert MessageManager.get_last_message(42) == 1


@pytest.mark.asyncio
async def test_config_file_is_the_only_tracked_message():
    bot = FakeBot()
    await MessageManager.send_or_edit(bot, 42, "меню")

    sent = await MessageManager.send_config_file(bot, 42, object(), "конфигурация")

    assert sent is True
    assert [call[0] for call in bot.calls] == ["message", "document", "delete"]
    assert MessageManager.get_last_message(42) == 2


@pytest.mark.asyncio
async def test_long_text_skips_banner_caption_limit(tmp_path):
    banner = tmp_path / "banner.jpg"
    banner.write_bytes(b"image")
    MessageManager.set_banner_path(str(banner))
    bot = FakeBot()

    await MessageManager.send_or_edit(bot, 42, "а" * 1025)

    assert [call[0] for call in bot.calls] == ["photo", "message"]


@pytest.mark.asyncio
async def test_theme_change_replaces_banner_media_in_place(tmp_path):
    theme_paths = {}
    for theme in ("theme1", "theme2", "theme3"):
        path = tmp_path / f"{theme}.png"
        path.write_bytes(b"image")
        theme_paths[theme] = {"menu": str(path)}
    MessageManager.set_banner_paths(theme_paths["theme3"], theme_paths)
    MessageManager.remember_theme(42, "theme1")
    bot = FakeBot()

    await MessageManager.send_or_edit(bot, 42, "первое", banner_name="menu")
    MessageManager.remember_theme(42, "theme2")
    await MessageManager.send_or_edit(bot, 42, "второе", banner_name="menu")

    assert [call[0] for call in bot.calls] == ["photo", "edit_media"]


def test_subscription_and_tariff_banners_use_number_free_menu_art(tmp_path):
    theme_paths = {}
    for theme in ("theme1", "theme2", "theme3"):
        paths = {}
        for name in (
            "menu", "subscription", "tariff-start", "tariff-family", "tariff-max",
            "tariff-ultra", "tariff-custom",
        ):
            path = tmp_path / f"{theme}-{name}.png"
            path.write_bytes(b"image")
            paths[name] = str(path)
        theme_paths[theme] = paths
    MessageManager.set_banner_paths(theme_paths["theme3"], theme_paths)

    for theme, paths in theme_paths.items():
        for name in (
            "subscription", "tariff-start", "tariff-family", "tariff-max",
            "tariff-ultra", "tariff-custom",
        ):
            assert MessageManager._get_banner(name, theme).path == paths["menu"]


@pytest.mark.asyncio
async def test_skips_stale_queued_renders_and_keeps_latest_screen():
    bot = FakeBot()
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    original_edit = bot.edit_message_text

    async def slow_first_edit(**kwargs):
        first_started.set()
        await release_first.wait()
        await original_edit(**kwargs)

    bot.edit_message_text = slow_first_edit
    await MessageManager.send_or_edit(bot, 42, "первое")

    first = asyncio.create_task(MessageManager.send_or_edit(bot, 42, "второе"))
    await first_started.wait()
    stale = asyncio.create_task(MessageManager.send_or_edit(bot, 42, "устаревшее"))
    latest = asyncio.create_task(MessageManager.send_or_edit(bot, 42, "последнее"))
    release_first.set()

    await asyncio.gather(first, stale, latest)

    assert [call[0] for call in bot.calls] == [
        "message", "edit_text", "edit_text",
    ]
    assert bot.calls[-1][1]["text"] == "последнее"
