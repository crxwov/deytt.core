"""Admin session guards and safe presentation helpers."""

import hmac
import re
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse

from app.database import db


_NETWORK_RESTART = re.compile(
    r"^/admin/api/servers/\d+/services/[a-z0-9_-]+/restart$"
)
_NETWORK_SERVICE_STATUS = re.compile(r"^/admin/api/servers/\d+/services$")
_NETWORK_OPERATION_JOB = re.compile(
    r"^/admin/api/servers/\d+/operations/[0-9a-f]{32}$"
)
_SUPPORT_TICKET = re.compile(r"^/admin/api/support/tickets(?:/[^/]+)?$")
_SUPPORT_REPLY = re.compile(r"^/admin/api/support/tickets/[^/]+/(?:reply|close)$")
_SUPPORT_DELIVERY = re.compile(r"^/admin/api/support/messages/[^/]+/delivery$")


def is_owner_role(role: str) -> bool:
    return role in {"owner", "admin"}


def role_allows_path(role: str, method: str, path: str) -> bool:
    """Allow non-owner staff only the read and operations paths they need."""
    role = "owner" if role == "admin" else role
    method = method.upper()
    path = urlsplit(path).path
    if role == "owner":
        return True
    if path in {"/admin/security", "/admin/api/security/sessions"} and method == "GET":
        return True
    if path == "/admin/security/step-up" and method in {"GET", "POST"}:
        return True
    if (
        (path.startswith("/admin/api/security/sessions/") or path.startswith("/admin/security/devices/"))
        and method == "POST"
    ):
        return True
    if role == "support":
        return (
            (method == "GET" and path in {"/admin/users", "/admin/support"})
            or (method == "GET" and bool(_SUPPORT_TICKET.fullmatch(path)))
            or (method == "POST" and bool(_SUPPORT_REPLY.fullmatch(path)))
            or (method == "POST" and bool(_SUPPORT_DELIVERY.fullmatch(path)))
        )
    if role == "network_operator":
        return (
            (method == "GET" and path == "/admin/servers")
            or (path == "/admin/security/step-up" and method in {"GET", "POST"})
            or (method == "GET" and bool(_NETWORK_SERVICE_STATUS.fullmatch(path)))
            or (method == "GET" and bool(_NETWORK_OPERATION_JOB.fullmatch(path)))
            or (method == "POST" and bool(_NETWORK_RESTART.fullmatch(path)))
        )
    if role == "observer":
        return method == "GET" and path in {
            "/admin/ops",
            "/admin/api/ops/health",
            "/admin/api/ops/external-probe",
            "/admin/api/system/stats",
        }
    return False


def safe_admin_route(path: str) -> str:
    """Drop queries and opaque identifiers before an admin path enters audit."""
    parts = []
    for part in urlsplit(path).path.split("/"):
        if len(part) >= 24 and re.fullmatch(r"[A-Za-z0-9_-]+", part):
            parts.append("{secret}")
        else:
            parts.append(part)
    return "/".join(parts)


def _admin_api_guard(request: Request, *, require_csrf: bool = True):
    """Единая проверка admin-сессии и CSRF для управляющих API."""
    session = db.get_session(request)
    if not session:
        return None, JSONResponse({"error": "требуется авторизация"}, status_code=401)
    role = session.get("role", "")
    if not session.get("mfa_verified"):
        return None, JSONResponse({"error": "сначала подтвердите MFA"}, status_code=403)
    if not role_allows_path(role, request.method, request.url.path):
        return None, JSONResponse({"error": "недостаточно прав для этого действия"}, status_code=403)
    if require_csrf and not hmac.compare_digest(
        str(request.headers.get("X-CSRF-Token", "")), str(session.get("csrf") or "")
    ):
        return None, JSONResponse({"error": "сессия устарела, обновите страницу"}, status_code=403)
    return session, None


def _admin_page_allowed(request: Request) -> bool:
    session = db.get_session(request)
    return bool(
        session
        and session.get("mfa_verified")
        and role_allows_path(session.get("role", ""), "GET", request.url.path)
    )


def _safe_csv_cell(value) -> str:
    """Не даёт табличным редакторам исполнять формулы из CSV-экспорта."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _serialize_daily_counts(rows) -> list[tuple[str, int]]:
    """Преобразует PostgreSQL date и счётчики в JSON-safe данные графиков."""
    return [(str(row[0]), int(row[1])) for row in rows]


def _escape_like(value: str) -> str:
    """Экранирует спецсимволы LIKE (%) и (_) для безопасной подстановки в SQL LIKE."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
