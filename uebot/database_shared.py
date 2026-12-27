# ruff: noqa: F401, F403, F405
# -*- coding: utf-8 -*-
"""Работа с PostgreSQL базой данных через asyncpg"""

import asyncio
import hashlib
import secrets
import logging
import re
from datetime import datetime
from typing import Optional, Dict, List, Any

import asyncpg

from config import DATABASE_DSN, DB_POOL_MAX_SIZE, DB_POOL_MIN_SIZE

logger = logging.getLogger(__name__)

PROMO_CODE_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}", re.ASCII)
PROMO_MAX_FAILED_ATTEMPTS = 5
PROMO_ATTEMPT_WINDOW_MINUTES = 15
PROMO_MAX_REWARD_MONTHS = 120


def _normalize_promo_code(raw_code: str) -> Optional[str]:
    """Нормализует только безопасный ASCII-формат, совпадающий с размером колонки БД."""
    if not isinstance(raw_code, str):
        return None
    code = raw_code.strip().lower()
    return code if PROMO_CODE_PATTERN.fullmatch(code) else None



__all__ = [name for name in globals() if not name.startswith("__")]
