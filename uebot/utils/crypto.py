# -*- coding: utf-8 -*-
"""Криптографические утилиты."""

import secrets
import hashlib
import base64
from typing import Optional


def generate_secure_token(length: int = 32) -> str:
    """
    Генерирует криптографически безопасный токен.
    
    Args:
        length: Длина токена в байтах
    
    Returns:
        Hex строка токена
    """
    return secrets.token_hex(length)


def generate_password(length: int = 16) -> str:
    """
    Генерирует криптографически безопасный пароль.
    
    Args:
        length: Длина пароля
    
    Returns:
        Случайный пароль
    """
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*"
    return ''.join(secrets.choice(alphabet) for _ in range(length))


def hash_password(password: str, salt: Optional[str] = None) -> tuple:
    """
    Хеширует пароль с солью используя SHA-256.
    
    Args:
        password: Исходный пароль
        salt: Соль (если None, будет сгенерирована)
    
    Returns:
        Кортеж (hashed_password, salt)
    """
    if salt is None:
        salt = secrets.token_hex(16)
    
    # Комбинируем соль и пароль
    salted = f"{salt}{password}".encode('utf-8')
    
    # Хешируем
    hashed = hashlib.sha256(salted).hexdigest()
    
    return hashed, salt


def verify_password(password: str, hashed: str, salt: str) -> bool:
    """
    Проверяет соответствие пароля хешу.
    
    Args:
        password: Исходный пароль
        hashed: Хеш для проверки
        salt: Соль
    
    Returns:
        True если пароль совпадает
    """
    computed_hash, _ = hash_password(password, salt)
    return secrets.compare_digest(computed_hash, hashed)


def generate_auth_code(length: int = 6) -> str:
    """
    Генерирует код аутентификации (цифровой).
    
    Args:
        length: Длина кода
    
    Returns:
        Строка из цифр
    """
    return ''.join(secrets.choice("0123456789") for _ in range(length))


def secure_compare(a: str, b: str) -> bool:
    """
    Безопасное сравнение строк (защита от timing attacks).
    
    Args:
        a: Первая строка
        b: Вторая строка
    
    Returns:
        True если строки равны
    """
    return secrets.compare_digest(a.encode('utf-8'), b.encode('utf-8'))


def encode_base64(data: bytes) -> str:
    """Кодирует данные в Base64."""
    return base64.b64encode(data).decode('utf-8')


def decode_base64(data: str) -> bytes:
    """Декодирует Base64 данные."""
    return base64.b64decode(data.encode('utf-8'))
