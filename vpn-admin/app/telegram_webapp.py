"""Telegram Mini App: проверка initData и сессии веб-кабинета.

Алгоритм валидации описан в https://core.telegram.org/bots/webapps
(раздел «Validating data received via the Mini App»):
  secret_key = HMAC_SHA256(key="WebAppData", msg=BOT_TOKEN)
  hash       = HMAC_SHA256(key=secret_key, msg=data_check_string)
где data_check_string — все поля initData (кроме hash и signature),
отсортированные по ключу, в формате key=value, склеенные переводом строки.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import unquote, unquote_plus

# initData старше этого срока не принимаем: сервер не должен «вспоминать»
# закрытые окна Mini App. Свежая копия всегда доступна через WebApp.ready().
MAX_INIT_DATA_AGE_SECONDS = 3600
MAX_INIT_DATA_FUTURE_SKEW_SECONDS = 60

SESSION_TTL = timedelta(days=30)
APP_SESSION_TTL = timedelta(days=180)

# Куки в Telegram WebView капризны, поэтому кабинет ходит с заголовком.
SESSION_HEADER = "X-TG-App-Token"


class InvalidInitData(ValueError):
    """initData не прошла проверку подписи или устарела."""


InitDataError = InvalidInitData


def redact_init_data(init_data: str) -> str:
    """Отладочный след initData: исходное percent-encoding сохраняется,
    но hash укорочен, а user заменён на (len, sha256-prefix).

    Это НЕ переигрываемые данные: без полного hash подписанную строку
    нельзя использовать для авторизации (нужен секрет, а не подпись).
    """
    parts = []
    for chunk in init_data.split("&"):
        key, sep, value = chunk.partition("=")
        if key == "hash":
            value = value[:8] + "…"
        elif key == "user":
            value = f"<len={len(value)} sha={hashlib.sha256(value.encode('utf-8')).hexdigest()[:8]}>"
        parts.append(f"{key}{sep}{value}")
    return "&".join(parts)


def _secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()


def build_data_check_string(params: Dict[str, str], exclude: tuple = ("hash",)) -> str:
    # В каноническую подпись входят все поля кроме самого hash.
    items = sorted(
        f"{key}={value}"
        for key, value in params.items()
        if key not in exclude
    )
    return "\n".join(items)


def _parse_fields(init_data: str, plus_to_space: bool) -> Dict[str, str]:
    """Разбор query string без сюрпризов: split по первому '='.

    plus_to_space=True — form-семантика (как parse_qsl/unquote_plus);
    False — «ленивые» энкодеры Telegram, где + и = внутри значений
    приются буквально (RFC 3986: в query '+' — просто sub-delim).
    """
    fields: Dict[str, str] = {}
    decoder = unquote_plus if plus_to_space else unquote
    for chunk in init_data.split("&"):
        key, sep, value = chunk.partition("=")
        if not sep:
            continue
        fields[decoder(key)] = decoder(value)
    return fields


def verify_init_data(bot_token: str, init_data: str, *, now: Optional[float] = None) -> Dict[str, Any]:
    """Проверяет подпись initData и возвращает разобранные поля.

    Бросает InvalidInitData при неверном hash, отсутствии пользователя или
    устаревшем auth_date. Значения полей — уже раскодированные из query string.
    """
    if not bot_token:
        raise InvalidInitData("bot token is not configured")
    if not init_data or len(init_data) > 8000:
        raise InvalidInitData("init_data is missing or too long")

    params: Dict[str, str] = {}
    calculated = ""
    received_hash = ""
    for plus_to_space in (True, False):
        parsed = _parse_fields(init_data, plus_to_space)
        received_hash = parsed.get("hash", "")
        if not received_hash:
            continue
        data_check_string = build_data_check_string(parsed)
        candidate = hmac.new(
            _secret_key(bot_token), data_check_string.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        if hmac.compare_digest(candidate, received_hash):
            params, calculated = parsed, candidate
            break
        params = params or parsed
    if not calculated:
        raise InvalidInitData("hash is missing" if not received_hash else "hash mismatch")

    try:
        auth_date = int(params.get("auth_date", "0"))
    except ValueError as exc:
        raise InvalidInitData("auth_date is not an integer") from exc
    if auth_date <= 0:
        raise InvalidInitData("auth_date is missing")
    reference = int(now if now is not None else time.time())
    if reference - auth_date < -MAX_INIT_DATA_FUTURE_SKEW_SECONDS:
        raise InvalidInitData("initData auth_date is in the future")
    if reference - auth_date > MAX_INIT_DATA_AGE_SECONDS:
        raise InvalidInitData("auth_date is too old")

    user: Optional[Dict[str, Any]] = None
    if params.get("user"):
        try:
            user = json.loads(params["user"])
        except json.JSONDecodeError as exc:
            raise InvalidInitData("user field is not valid JSON") from exc
    if not user or not str(user.get("id", "")).isdigit():
        raise InvalidInitData("user id is missing")

    return {
        "tg_id": int(user["id"]),
        "username": str(user.get("username") or ""),
        "first_name": str(user.get("first_name") or ""),
        "last_name": str(user.get("last_name") or ""),
        "language_code": str(user.get("language_code") or "ru"),
        "is_premium": bool(user.get("is_premium")),
        "auth_date": auth_date,
        "query_id": params.get("query_id", ""),
        "start_param": params.get("start_param", ""),
    }


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    # В БД храним только SHA-256 токена: дамп таблицы не даёт готовых сессий.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_expiry(now: Optional[datetime] = None, ttl: Optional[timedelta] = None) -> datetime:
    base = now or datetime.now(timezone.utc).replace(tzinfo=None)
    return base + (ttl or SESSION_TTL)
