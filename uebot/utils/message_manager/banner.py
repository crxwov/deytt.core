"""Баннеры и темы: конфигурация путей и выбор баннера для окна.

Vyvozheno iz utils.message_manager (ответственность за баннер/тему).
"""

import logging
import os
from typing import Dict, Optional

from aiogram.types import FSInputFile

logger = logging.getLogger("utils.message_manager.banner")


class BannerMixin:
    """Хранилище путей баннеров и их выбор по теме."""

    # Путь к баннеру (загружается из config)
    _banner_path: Optional[str] = None
    _banner_paths: Dict[str, str] = {}
    _banner_theme_paths: Dict[str, Dict[str, str]] = {}
    _user_themes: Dict[int, str] = {}
    _default_theme = "theme3"
    _valid_themes = frozenset({"theme1", "theme2", "theme3"})

    @classmethod
    def set_banner_path(cls, path: str):
        """Устанавливает путь к файлу баннера."""
        cls._banner_path = path
        cls._banner_paths = {}
        cls._banner_theme_paths = {}
        logger.info(f"[MSG] Баннер установлен: {path}")

    @classmethod
    def set_banner_paths(
        cls,
        paths: Dict[str, str],
        theme_paths: Optional[Dict[str, Dict[str, str]]] = None,
        default: str = "menu",
        default_theme: str = "theme3",
    ):
        """Устанавливает комплект тематических баннеров."""
        cls._banner_paths = dict(paths)
        cls._banner_theme_paths = {
            theme: dict(theme_map)
            for theme, theme_map in (theme_paths or {}).items()
        }
        cls._banner_theme_paths.setdefault("theme3", dict(paths))
        cls._default_theme = cls._normalize_theme(default_theme)
        cls._banner_path = cls._banner_paths.get(default)
        logger.info("[MSG] Установлен комплект баннеров: %s", ", ".join(sorted(paths)))

    @classmethod
    def _normalize_theme(cls, theme: Optional[str]) -> str:
        return theme if theme in cls._valid_themes else cls._default_theme

    @classmethod
    async def _get_user_theme(cls, chat_id: int) -> str:
        cached = cls._user_themes.get(chat_id)
        if cached:
            return cls._normalize_theme(cached)
        theme = cls._default_theme
        try:
            from database import Database

            if Database._pool is not None:
                theme = await Database.get_user_theme(chat_id)
        except Exception as error:
            logger.warning("[MSG] Не удалось прочитать тему пользователя: %s", error)
        theme = cls._normalize_theme(theme)
        cls._user_themes[chat_id] = theme
        return theme

    @classmethod
    def remember_theme(cls, chat_id: int, theme: str) -> str:
        """Кэширует только разрешённую тему после успешного сохранения."""
        normalized = cls._normalize_theme(theme)
        cls._user_themes[chat_id] = normalized
        return normalized

    @classmethod
    def _get_banner(
        cls, name: Optional[str] = None, theme: Optional[str] = None,
    ) -> Optional[FSInputFile]:
        """Возвращает объект баннера для отправки."""
        normalized_theme = cls._normalize_theme(theme)
        if cls._banner_theme_paths:
            paths = cls._banner_theme_paths.get(normalized_theme)
            if paths is None:
                logger.warning("[MSG] Не задан набор баннеров для темы %s", normalized_theme)
                return None
        else:
            paths = cls._banner_paths

        # These illustrations encode the retired device grid and show misleading limits.
        if name == "subscription" or (name and name.startswith("tariff-")):
            name = "menu"
        path = paths.get(name) if name else paths.get("menu", cls._banner_path)
        if not path:
            logger.warning("[MSG] Не задан баннер темы=%s, name=%s", normalized_theme, name)
            return None
        if not os.path.isfile(path):
            logger.warning(
                "[MSG] Не найден файл баннера темы=%s, name=%s, path=%s",
                normalized_theme, name, path,
            )
            return None
        return FSInputFile(path)
