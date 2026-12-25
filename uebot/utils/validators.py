# -*- coding: utf-8 -*-
"""Валидаторы данных."""

import re
from typing import Optional


class Validators:
    """Коллекция валидаторов для пользовательских данных."""
    
    # Telegram ID: положительное целое число
    TG_ID_PATTERN = re.compile(r'^\d+$')
    
    # Имя пользователя Telegram: буквы, цифры, подчёркивания
    USERNAME_PATTERN = re.compile(r'^[a-zA-Z0-9_]{3,32}$')
    
    # Название ключа: буквы, цифры, пробелы, дефисы, подчёркивания
    KEY_NAME_PATTERN = re.compile(r'^[\w\s\-]{1,50}$')
    
    # IP адрес
    IP_PATTERN = re.compile(r'^(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)$')
    
    # Порт: 1-65535
    PORT_PATTERN = re.compile(r'^(?:[1-9]\d{0,3}|[1-5]\d{4}|6[0-4]\d{3}|65[0-4]\d{2}|655[0-2]\d|6553[0-5])$')
    
    @classmethod
    def validate_tg_id(cls, value: str) -> bool:
        """Валидирует Telegram ID."""
        if not value or not isinstance(value, str):
            return False
        return bool(cls.TG_ID_PATTERN.match(value))
    
    @classmethod
    def validate_username(cls, username: Optional[str]) -> bool:
        """Валидирует username Telegram."""
        if not username:
            return True  # Username опционален
        return bool(cls.USERNAME_PATTERN.match(username))
    
    @classmethod
    def validate_key_name(cls, name: str) -> bool:
        """Валидирует название VPN ключа."""
        if not name or not isinstance(name, str):
            return False
        return bool(cls.KEY_NAME_PATTERN.match(name.strip()))
    
    @classmethod
    def validate_ip(cls, ip: str) -> bool:
        """Валидирует IP адрес."""
        if not ip or not isinstance(ip, str):
            return False
        return bool(cls.IP_PATTERN.match(ip))
    
    @classmethod
    def validate_port(cls, port: int) -> bool:
        """Валидирует номер порта."""
        if not isinstance(port, int):
            return False
        return 1 <= port <= 65535
    
    @classmethod
    def sanitize_string(cls, value: str, max_length: int = 255) -> str:
        """
        Очищает строку от опасных символов.
        
        Args:
            value: Исходная строка
            max_length: Максимальная длина
        
        Returns:
            Очищенная строка
        """
        if not value:
            return ""
        
        # Удаляем null bytes и control characters
        cleaned = ''.join(c for c in value if ord(c) >= 32 and ord(c) != 127)
        
        # Обрезаем до максимальной длины
        return cleaned[:max_length].strip()
    
    @classmethod
    def validate_base64(cls, value: str) -> bool:
        """Проверяет, является ли строка валидным Base64."""
        import base64
        try:
            if not value or not isinstance(value, str):
                return False
            # Проверяем формат
            if len(value) % 4 != 0:
                return False
            # Пытаемся декодировать
            base64.b64decode(value, validate=True)
            return True
        except Exception:
            return False
    
    @classmethod
    def validate_url(cls, url: str) -> bool:
        """Валидирует URL."""
        url_pattern = re.compile(
            r'^https?://'  # http:// или https://
            r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|'  # domain
            r'localhost|'  # localhost
            r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'  # or IP
            r'(?::\d+)?'  # optional port
            r'(?:/?|[/?]\S+)$', re.IGNORECASE
        )
        return bool(url_pattern.match(url)) if url else False


# Глобальный экземпляр
validators = Validators()
