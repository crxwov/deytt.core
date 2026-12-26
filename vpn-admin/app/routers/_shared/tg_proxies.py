"""Helpers для тематики Telegram-прокси.

Рендер строк БД → dict для шаблонов, форматирование трафика/сроков и проверка
внутреннего токена бот→панель. Публичный API роутера не меняется.
"""

import hmac
from datetime import datetime, timezone

from app.config import settings
from app.usage_tracker import format_bytes

GB = 2 ** 30
MAX_PROXY_PER_USER = 10
PROXY_SELECT = (
    "SELECT p.id, p.tg_id, u.username, u.first_name, p.name, p.endpoint, p.port, "
    "p.mode, p.secret_hex, p.tls_domain, p.max_conns, p.quota_bytes, p.expires_at, "
    "p.status, p.note, p.curr_connects, p.last_seen_at, p.created_at, p.revoked_at, "
    "COALESCE(c.total_octets, 0), COALESCE(c.total_connects, 0), "
    "COALESCE(s.name, s.region, s.host) "
    "FROM tg_proxies p "
    "LEFT JOIN tg_users u ON u.tg_id = p.tg_id "
    "LEFT JOIN tg_proxy_counters c ON c.proxy_id = p.id "
    "LEFT JOIN servers s ON s.id = p.server_id "
)


def _internal_token_ok(request) -> bool:
    """Сверка внутреннего токена бот→панель (тот же секрет, что miniapp-мост).

    Constant-time сравнение, чтобы не светить длину/содержимое через тайминг.
    """
    expected = settings.miniapp_internal_token
    provided = request.headers.get("X-Internal-Token", "")
    client = getattr(request, "client", None)
    client_host = getattr(client, "host", None)
    # Starlette TestClient uses ``testclient``; production requests must come
    # only from the loopback reverse-proxy/bot boundary.
    if client_host and client_host not in {"127.0.0.1", "::1", "testclient"}:
        return False
    if client_host in {"127.0.0.1", "::1"} and (
        request.headers.get("X-Forwarded-For") or request.headers.get("X-Real-IP")
    ):
        return False
    if not expected or not provided:
        return False
    return hmac.compare_digest(str(expected), str(provided))


def _proxy_row_to_dict(row, link: str, tme_link: str) -> dict:
    return {
        "id": row[0], "tg_id": row[1], "username": row[2], "first_name": row[3],
        "name": row[4], "endpoint": row[5], "port": row[6], "mode": row[7],
        "secret_hex": row[8], "tls_domain": row[9], "max_conns": row[10],
        "quota_bytes": int(row[11] or 0), "expires_at": row[12], "status": row[13],
        "note": row[14], "curr_connects": int(row[15] or 0), "last_seen_at": row[16],
        "created_at": row[17], "revoked_at": row[18], "total_octets": int(row[19] or 0),
        "total_connects": int(row[20] or 0), "server_name": row[21],
        "link": link, "tme_link": tme_link,
    }


def _fmt_relative(value) -> str:
    if not value:
        return "—"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    delta = now - value
    total = int(delta.total_seconds())
    if total < 90:
        return "только что"
    if total < 3600:
        return f"{total // 60} мин назад"
    if total < 86400:
        return f"{total // 3600} ч назад"
    return f"{total // 86400} дн назад"


def _decorate_proxy(item: dict) -> dict:
    """Отформатированные строки для шаблона (без логики в Jinja)."""
    user = f"@{item['username']}" if item["username"] else (item["first_name"] or str(item["tg_id"]))
    item["user_fmt"] = user
    item["link_short"] = item["link"][:44] + ("…" if len(item["link"]) > 44 else "")
    item["traffic_fmt"] = format_bytes(item["total_octets"])
    item["quota_gb"] = round(item["quota_bytes"] / GB, 2) if item["quota_bytes"] else 0
    item["quota_fmt"] = ("∞" if not item["quota_bytes"] else f"квота {format_bytes(item['quota_bytes'])}")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    item["expired"] = bool(item["expires_at"] and item["expires_at"] < now)
    item["expires_days"] = int((item["expires_at"] - now).days) if item["expires_at"] and item["expires_at"] > now else 0
    item["expires_fmt"] = item["expires_at"].strftime("%d.%m.%Y") if item["expires_at"] else ""
    item["activity_fmt"] = (
        "онлайн" if item["curr_connects"] > 0 else _fmt_relative(item["last_seen_at"])
    )
    return item
