"""Отправка и редактирование окон (single-window UX) с учётом баннеров.

Vyvozheno iz utils.message_manager (ответственность за рендер/отправку окна).
"""

import logging
from html.parser import HTMLParser
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, InputMediaPhoto

logger = logging.getLogger("utils.message_manager.sending")


class _VisibleCaptionText(HTMLParser):
    """Collect caption text while ignoring markup and link destinations."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _caption_length(text: str, parse_mode: Optional[str]) -> int:
    """Count visible UTF-16 units, as Telegram does after parsing entities."""
    if isinstance(parse_mode, str) and parse_mode.lower() == "html":
        parser = _VisibleCaptionText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    return len(text.encode("utf-16-le")) // 2


class SendingMixin:
    """Редактирование текущего окна или создание нового."""

    @classmethod
    async def send_or_edit(
        cls, bot: Bot, chat_id: int, text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
        parse_mode: Optional[str] = None,
        banner_name: Optional[str] = None,
    ) -> int:
        """Редактирует текущее окно или создаёт его при смене типа сообщения.

        Обычная навигация с баннером меняет только caption и клавиатуру —
        Telegram не загружает фото повторно. Новое сообщение требуется лишь
        при переходе между photo/text/document или после рестарта процесса,
        когда тип сохранённого сообщения неизвестен.

        Returns:
            message_id отправленного сообщения
        """
        request_version = cls._render_versions.get(chat_id, 0) + 1
        cls._render_versions[chat_id] = request_version

        async with cls._get_chat_lock(chat_id):
            if request_version != cls._render_versions.get(chat_id):
                return cls._last_messages.get(chat_id, 0)

            theme = await cls._get_user_theme(chat_id) if cls._banner_paths else cls._default_theme
            active_banner = (
                banner_name or cls._last_banner_names.get(chat_id) or "menu"
            ) if cls._banner_paths else None
            banner = cls._get_banner(active_banner, theme)
            is_long = _caption_length(text, parse_mode) > 1024
            desired_kind = "text" if is_long or not banner else "photo"
            previous_id = await cls._get_tracked_message_id(chat_id)
            previous_kind = cls._last_message_kinds.get(chat_id)
            previous_banner = cls._last_banner_names.get(chat_id)
            previous_theme = cls._last_banner_themes.get(chat_id)
            previous_companion = cls._companion_banner_ids.get(chat_id)

            same_visual = previous_banner == active_banner and previous_theme == theme
            if (
                previous_id is not None
                and previous_kind == "photo"
                and desired_kind == "photo"
                and not same_visual
            ):
                try:
                    await bot.edit_message_media(
                        chat_id=chat_id,
                        message_id=previous_id,
                        media=InputMediaPhoto(
                            media=banner,
                            caption=text,
                            parse_mode=parse_mode,
                        ),
                        reply_markup=reply_markup,
                    )
                    cls._last_banner_names[chat_id] = active_banner
                    cls._last_banner_themes[chat_id] = theme
                    return previous_id
                except TelegramAPIError as error:
                    logger.debug(
                        "[MSG] Медиа текущего окна нельзя заменить, создаём новое: %s",
                        error,
                    )

            if (
                is_long
                and previous_id is not None
                and previous_kind == "text"
                and previous_companion
                and banner
                and not same_visual
            ):
                try:
                    await bot.edit_message_media(
                        chat_id=chat_id,
                        message_id=previous_companion,
                        media=InputMediaPhoto(media=banner),
                    )
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=previous_id,
                        text=text,
                        reply_markup=reply_markup,
                        parse_mode=parse_mode,
                    )
                    cls._last_banner_names[chat_id] = active_banner
                    cls._last_banner_themes[chat_id] = theme
                    return previous_id
                except TelegramAPIError as error:
                    logger.debug(
                        "[MSG] Длинное окно нельзя обновить на месте, создаём новое: %s",
                        error,
                    )

            same_layout = (
                previous_kind == desired_kind
                and (desired_kind != "photo" or same_visual)
                and (not is_long or bool(previous_companion) == bool(banner))
                and (not is_long or same_visual)
            )
            if previous_id is not None and same_layout:
                try:
                    if desired_kind == "photo":
                        await bot.edit_message_caption(
                            chat_id=chat_id,
                            message_id=previous_id,
                            caption=text,
                            reply_markup=reply_markup,
                            parse_mode=parse_mode,
                        )
                    else:
                        await bot.edit_message_text(
                            chat_id=chat_id,
                            message_id=previous_id,
                            text=text,
                            reply_markup=reply_markup,
                            parse_mode=parse_mode,
                        )
                    return previous_id
                except TelegramAPIError as error:
                    if "message is not modified" in str(error).lower():
                        return previous_id
                    logger.debug(
                        "[MSG] Текущее окно нельзя отредактировать, заменяем: %s",
                        error,
                    )

            try:
                companion_id = None
                if is_long and banner:
                    companion = await bot.send_photo(
                        chat_id=chat_id,
                        photo=banner,
                    )
                    companion_id = companion.message_id
                    msg = await bot.send_message(
                        chat_id=chat_id,
                        text=text,
                        reply_markup=reply_markup,
                        parse_mode=parse_mode,
                    )
                elif banner:
                    msg = await bot.send_photo(
                        chat_id=chat_id,
                        photo=banner,
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode=parse_mode
                    )
                else:
                    msg = await bot.send_message(
                        chat_id=chat_id,
                        text=text,
                        reply_markup=reply_markup,
                        parse_mode=parse_mode
                    )

                await cls._track_message(
                    chat_id, msg.message_id, desired_kind,
                )
                if active_banner:
                    cls._last_banner_names[chat_id] = active_banner
                    cls._last_banner_themes[chat_id] = theme
                else:
                    cls._last_banner_names.pop(chat_id, None)
                    cls._last_banner_themes.pop(chat_id, None)
                if companion_id:
                    cls._companion_banner_ids[chat_id] = companion_id
                else:
                    cls._companion_banner_ids.pop(chat_id, None)
                if previous_id is not None and previous_id != msg.message_id:
                    try:
                        await bot.delete_message(
                            chat_id=chat_id, message_id=previous_id,
                        )
                    except TelegramAPIError:
                        pass
                if previous_companion and previous_companion != companion_id:
                    try:
                        await bot.delete_message(
                            chat_id=chat_id, message_id=previous_companion,
                        )
                    except TelegramAPIError:
                        pass
                return msg.message_id
            except TelegramAPIError as e:
                companion_id = locals().get("companion_id")
                if companion_id:
                    try:
                        await bot.delete_message(
                            chat_id=chat_id, message_id=companion_id,
                        )
                    except TelegramAPIError:
                        pass
                logger.error(f"[MSG] Ошибка отправки сообщения: {e}")
                return 0

    @classmethod
    async def delete_last_message(cls, bot: Bot, chat_id: int):
        """Удаляет последнее отслеживаемое сообщение."""
        async with cls._get_chat_lock(chat_id):
            await cls._delete_tracked_message(bot, chat_id)

    @classmethod
    async def send_config_file(
        cls, bot: Bot, chat_id: int,
        document, caption: str = "",
        parse_mode: str = None,
        reply_markup=None,
    ) -> bool:
        """Отправляет файл конфига как единственное актуальное сообщение.

        Returns:
            True если отправка успешна, False иначе.
        """
        async with cls._get_chat_lock(chat_id):
            previous_id = await cls._get_tracked_message_id(chat_id)
            previous_companion = cls._companion_banner_ids.get(chat_id)
            try:
                msg = await bot.send_document(
                    chat_id=chat_id,
                    document=document,
                    caption=caption,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup,
                )
                await cls._track_message(chat_id, msg.message_id, "document")
                cls._last_banner_names.pop(chat_id, None)
                cls._last_banner_themes.pop(chat_id, None)
                cls._companion_banner_ids.pop(chat_id, None)
                if previous_id is not None and previous_id != msg.message_id:
                    try:
                        await bot.delete_message(
                            chat_id=chat_id, message_id=previous_id,
                        )
                    except TelegramAPIError:
                        pass
                if previous_companion:
                    try:
                        await bot.delete_message(
                            chat_id=chat_id, message_id=previous_companion,
                        )
                    except TelegramAPIError:
                        pass
                return True
            except TelegramAPIError as e:
                logger.error(f"[MSG] Ошибка отправки файла: {e}")
                return False
            except Exception as e:
                logger.error(f"[MSG] Неожиданная ошибка отправки файла: {type(e).__name__}: {e}")
                return False

    @classmethod
    async def clear_chat(cls, bot: Bot, chat_id: int):
        """Очищает последнее отслеживаемое сообщение пользователя."""
        await cls.delete_last_message(bot, chat_id)

    @classmethod
    def set_last_message(cls, chat_id: int, message_id: int):
        """Устанавливает ID последнего сообщения вручную (для совместимости)."""
        cls._last_messages[chat_id] = message_id
        cls._last_message_kinds.pop(chat_id, None)
        cls._last_banner_names.pop(chat_id, None)
        cls._last_banner_themes.pop(chat_id, None)
        cls._companion_banner_ids.pop(chat_id, None)

    @classmethod
    def get_last_message(cls, chat_id: int) -> Optional[int]:
        """Возвращает ID последнего сообщения."""
        return cls._last_messages.get(chat_id)
