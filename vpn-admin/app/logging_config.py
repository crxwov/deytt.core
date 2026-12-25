"""Настройка логирования с ротацией"""
import logging
import os
import re
from pathlib import Path
from logging.handlers import RotatingFileHandler


_SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"(?i)(/(?:sub|amnezia)/token/)[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?i)\b(?:hy2|vless|vpn)://[^\s'\"]+"),
    re.compile(r"(?i)postgres(?:ql)?://[^\s@]+@"),
    re.compile(
        r"(?i)(['\"]?(?:sub_token|privatekey|presharedkey|password)['\"]?"
        r"\s*[:=]\s*['\"]?)[^'\"\s,}]+"
    ),
)


def redact_sensitive_text(value: object) -> str:
    """Remove bearer tokens, configs and credentials from log messages."""
    text = str(value)
    text = _SENSITIVE_VALUE_PATTERNS[0].sub(r"\1<redacted>", text)
    text = _SENSITIVE_VALUE_PATTERNS[1].sub("<redacted-vpn-uri>", text)
    text = _SENSITIVE_VALUE_PATTERNS[2].sub("postgresql://<redacted>@", text)
    text = _SENSITIVE_VALUE_PATTERNS[3].sub(r"\1<redacted>", text)
    return text


class SensitiveDataFilter(logging.Filter):
    """Last-resort guard against accidental secret disclosure in any handler."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_sensitive_text(record.getMessage())
        record.args = ()
        return True

def setup_logging():
    """Настраивает логирование в файл и консоль"""
    
    # Директория для логов
    LOG_DIR = Path(__file__).parent.parent / "logs"
    LOG_DIR.mkdir(exist_ok=True)
    
    LOG_FILE = LOG_DIR / "app.log"
    
    # Формат логов
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Корневой логгер
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    
    # Удаляем старые хендлеры (чтобы не дублировались при перезапуске)
    root_logger.handlers = []
    
    # 1. Консольный хендлер (для systemd и docker)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)
    console_handler.addFilter(SensitiveDataFilter())
    root_logger.addHandler(console_handler)
    
    # 2. Файловый хендлер с ротацией
    # Хранит 5 файлов по 10 МБ каждый = макс 50 МБ логов
    file_handler = RotatingFileHandler(
        filename=LOG_FILE,
        maxBytes=10 * 1024 * 1024,  # 10 МБ
        backupCount=5,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)
    file_handler.addFilter(SensitiveDataFilter())
    root_logger.addHandler(file_handler)
    
    # Подавляем шумные логи uvicorn (но оставляем важное)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    
    # Логируем старт
    root_logger.info("=" * 60)
    root_logger.info("deytt. | vpn admin запущен")
    root_logger.info(f"Логи пишутся в: {LOG_FILE}")
    root_logger.info("=" * 60)
    
    return root_logger

# Функция для получения логгера конкретного модуля
def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
