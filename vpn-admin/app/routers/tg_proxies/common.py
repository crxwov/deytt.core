# ruff: noqa: F401, F403, F405
"""Route group: выдача персональных Telegram-прокси (MTProxy).

Страница `/admin/tg-proxies` и JSON-API. Тяжёлая логика (SSH, рендер конфигов,
метрики) живёт в `app.mtproxy`; здесь только валидация, транзакции БД и
ответы. Все mutation-эндпоинты защищены `_admin_api_guard` с CSRF.
"""

from datetime import timedelta

from app import awg_quota, mtproxy
from app.routers._shared.tg_proxies import (
    GB,
    MAX_PROXY_PER_USER,
    PROXY_SELECT,
    _decorate_proxy,
    _internal_token_ok,
    _proxy_row_to_dict,
)

from ..shared import *  # noqa: F401,F403


async def _json_body(request):
    """Read a JSON object and let routes turn malformed input into HTTP 400."""
    try:
        body = await request.json()
    except (TypeError, ValueError):
        return None
    return body if isinstance(body, dict) else None


async def _safe_sync(server_id):
    """Применить конфиг узла и вернуть ошибку без ложного успеха."""
    if not server_id:
        return {"changed": False, "error": "нет данных узла"}
    try:
        return await mtproxy.sync_server(db, int(server_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[TG-PROXIES] deploy failed server_id=%s: %s", server_id, exc)
        return {
            "changed": False,
            "error": "узел не ответил; нажмите «синхронизировать»",
        }


__all__ = [name for name in globals() if not name.startswith("__")]
