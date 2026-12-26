"""Security middleware and utilities for VPN admin panel."""

from __future__ import annotations

import hmac
import logging
import re
from datetime import datetime
from ipaddress import ip_address, ip_network
from typing import List
from urllib.parse import quote, urlsplit

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, RedirectResponse, Response

logger = logging.getLogger(__name__)

PERMANENT_BAN_YEAR = 9999
PERMANENT_BAN_UNTIL = datetime(9999, 12, 31, 0, 0, 0)


def is_protected_ip(ip: str) -> bool:
    """Return True if an IP must never be permanently banned."""
    cleaned = (ip or "").strip()
    if not cleaned or cleaned == "unknown":
        return True
    try:
        addr = ip_address(cleaned)
    except ValueError:
        return True
    if addr.is_loopback:
        return True
    from app.config import settings

    raw = str(getattr(settings, "admin_ban_allowlist", "") or "")
    for entry in raw.split(","):
        candidate = entry.strip()
        if not candidate:
            continue
        try:
            if addr in ip_network(candidate, strict=False):
                return True
        except ValueError:
            continue
    return False

# Assets loaded by unauthenticated pages (auth_base.html, marketing_landing.html).
PUBLIC_ADMIN_STATIC_PATHS = frozenset({
    "/admin/static/js/theme.js",
    "/admin/static/js/login.js",
    "/admin/static/css/admin-v8.css",
    "/admin/static/css/login-v8.css",
    "/admin/static/css/marketing_landing.css",
})


def get_client_ip(request: Request) -> str:
    """Extract client IP, trusting forwarding headers only from loopback proxy.

    Direct public access must not be able to spoof the login rate-limit key.
    """
    peer_ip = request.client.host if request.client else "unknown"
    try:
        trusted_proxy = ip_address(peer_ip).is_loopback
    except ValueError:
        trusted_proxy = False

    if trusted_proxy:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            # nginx appends the actual peer to X-Forwarded-For. Use the
            # rightmost valid address so a client-supplied prefix cannot pick
            # an arbitrary rate-limit bucket.
            for candidate in reversed(forwarded_for.split(",")):
                candidate = candidate.strip()
                try:
                    return str(ip_address(candidate))
                except ValueError:
                    continue

        real_ip = request.headers.get("x-real-ip", "")
        if real_ip:
            try:
                return str(ip_address(real_ip.strip()))
            except ValueError:
                pass

    return peer_ip


class AdminPathPrefixMiddleware(BaseHTTPMiddleware):
    """Keep relative admin redirects inside the `/admin` namespace.

    Administrative handlers share an ``APIRouter(prefix="/admin")`` but some
    legacy redirects still use root-relative targets. Only requests already in
    the administrative namespace are rewritten, so public subscription and
    campaign links remain untouched.
    """

    EXCLUDED_PREFIXES: List[str] = [
        "/sub/", "/amnezia/", "/api/hysteria-auth", "/health", "/static/"
    ]
    REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}

    def __init__(self, app, prefix: str = "/admin") -> None:
        super().__init__(app)
        self.prefix = prefix.rstrip("/")

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        response: Response = await call_next(request)

        if not request.url.path.startswith(self.prefix + "/"):
            return response

        if response.status_code not in self.REDIRECT_STATUS_CODES:
            return response

        location = response.headers.get("location")
        if not location:
            return response

        path = location.split("?", 1)[0].split("#", 1)[0]
        if any(path.startswith(excluded) for excluded in self.EXCLUDED_PREFIXES):
            return response

        if path.startswith(self.prefix + "/") or path == self.prefix:
            return response

        if path.startswith("/"):
            prefixed = self.prefix + path
            response.headers["location"] = location.replace(path, prefixed, 1)

        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds security headers and masks server identity.

    Excludes subscription endpoints (/sub/, /api/hysteria-auth, /health)
    because VPN clients (Happ/Hiddify) cannot parse responses with
    CSP or X-Frame-Options headers.
    """

    CLIENT_PATHS: List[str] = ["/sub/", "/amnezia/", "/api/hysteria-auth", "/api/external-probe/"]
    STATIC_PATHS: List[str] = ["/static/", "/admin/static/"]

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        response: Response = await call_next(request)

        # Mask server identity
        response.headers["Server"] = "nginx"

        path = request.url.path
        sensitive_client_path = any(
            path.startswith(prefix) for prefix in self.CLIENT_PATHS
        )
        static_asset_path = any(path.startswith(prefix) for prefix in self.STATIC_PATHS)

        # These headers are safe for machine-readable subscription responses.
        response.headers["X-Content-Type-Options"] = "nosniff"
        if sensitive_client_path:
            response.headers["Cache-Control"] = "no-store, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        elif path.startswith("/api/tg/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store, max-age=0"
            response.headers["Pragma"] = "no-cache"
        elif static_asset_path and response.status_code == 200:
            if path.startswith("/admin/static/") and path not in PUBLIC_ADMIN_STATIC_PATHS:
                response.headers["Cache-Control"] = "private, max-age=300"
            else:
                # Assets are shared by every full-page tab transition. A short
                # freshness window removes repeated round trips while keeping an
                # unversioned deployment update visible within five minutes.
                response.headers["Cache-Control"] = (
                    "public, max-age=300, stale-while-revalidate=86400"
                )

        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )

        # Happ and other VPN clients do not need browser-only CSP/frame headers.
        if sensitive_client_path:
            return response

        # Standard browser security headers
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

        # Existing templates use inline styles; scripts are external and stay self-only.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data:; "
            "script-src 'self'; "
            "connect-src 'self' https://crypto.happ.su;"
        )

        if request.url.path.startswith("/admin/") and not request.url.path.startswith(
            "/admin/static/"
        ):
            response.headers["Cache-Control"] = "no-store"

        # Prevent browser caching for HTML pages (ensures updates are visible immediately)
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"

        return response


class LoginRateLimiter:
    """Sliding-window rate limiter protecting against brute-force login attacks.

    Tracks failed login attempts in PostgreSQL, so the limit is shared by
    worker processes and survives an application restart.
    """

    def __init__(self, max_attempts: int = 5, window_seconds: int = 900) -> None:
        """Initialize rate limiter.

        Args:
            max_attempts: Maximum failed attempts allowed within the window.
            window_seconds: Time window in seconds (default: 15 minutes).
        """
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        logger.info(
            "[RATELIMIT] LoginRateLimiter initialized: max=%s, window=%ss",
            max_attempts,
            window_seconds,
        )

    async def _state(self, ip: str):
        # Import lazily to keep this low-level security module importable while
        # the database singleton is being initialized.
        from app.database import db

        async with db.connect() as connection:
            return await (await connection.execute(
                "SELECT failed_count, blocked_until, window_started_at "
                "FROM login_rate_limits WHERE ip_address=?",
                (ip,),
            )).fetchone()

    async def is_blocked(self, ip: str) -> bool:
        """Check whether an IP is currently blocked in the shared store."""
        row = await self._state(ip)
        if not row or row[1] is None:
            return False
        blocked_until = row[1]
        now = datetime.now(blocked_until.tzinfo) if blocked_until.tzinfo else datetime.utcnow()
        return blocked_until > now

    async def is_permanent_ban(self, ip: str) -> bool:
        """Return True if an IP is permanently banned."""
        row = await self._state(ip)
        if not row or row[1] is None:
            return False
        return row[1].year >= PERMANENT_BAN_YEAR

    async def get_remaining_seconds(self, ip: str) -> int:
        """Return seconds remaining until the IP is unblocked."""
        row = await self._state(ip)
        if not row or row[1] is None:
            return 0
        blocked_until = row[1]
        if blocked_until.year >= PERMANENT_BAN_YEAR:
            return 0
        now = datetime.now(blocked_until.tzinfo) if blocked_until.tzinfo else datetime.utcnow()
        return max(0, int((blocked_until - now).total_seconds()))

    async def record_failed_attempt(self, ip: str, *, reason: str = "login_failed") -> bool:
        """Record a failed login or suspicious probe attempt.

        Non-protected IPs are permanently banned once they hit max_attempts.
        Protected IPs (loopback / allowlist) only get a temporary cooldown.
        """
        from app.database import db

        permanent = not is_protected_ip(ip)
        async with db.connect() as connection:
            if permanent:
                row = await (await connection.execute(
                    """
                    INSERT INTO login_rate_limits
                        (ip_address, failed_count, window_started_at, blocked_until)
                    VALUES (?, 1, NOW(), NULL)
                    ON CONFLICT (ip_address) DO UPDATE SET
                        failed_count = CASE
                            WHEN login_rate_limits.blocked_until >= TIMESTAMP '9999-01-01 00:00:00'
                            THEN login_rate_limits.failed_count + 1
                            WHEN login_rate_limits.window_started_at <=
                                 NOW() - (?::double precision * INTERVAL '1 second')
                            THEN 1
                            ELSE login_rate_limits.failed_count + 1
                        END,
                        window_started_at = CASE
                            WHEN login_rate_limits.blocked_until >= TIMESTAMP '9999-01-01 00:00:00'
                            THEN login_rate_limits.window_started_at
                            WHEN login_rate_limits.window_started_at <=
                                 NOW() - (?::double precision * INTERVAL '1 second')
                            THEN NOW()
                            ELSE login_rate_limits.window_started_at
                        END,
                        blocked_until = CASE
                            WHEN login_rate_limits.blocked_until >= TIMESTAMP '9999-01-01 00:00:00'
                            THEN login_rate_limits.blocked_until
                            WHEN login_rate_limits.window_started_at <=
                                 NOW() - (?::double precision * INTERVAL '1 second')
                            THEN NULL
                            WHEN login_rate_limits.failed_count + 1 >= ?
                            THEN TIMESTAMP '9999-12-31 00:00:00'
                            ELSE login_rate_limits.blocked_until
                        END
                    RETURNING failed_count, blocked_until
                    """,
                    (ip, self.window_seconds, self.window_seconds,
                     self.window_seconds, self.max_attempts),
                )).fetchone()
            else:
                row = await (await connection.execute(
                    """
                    INSERT INTO login_rate_limits
                        (ip_address, failed_count, window_started_at, blocked_until)
                    VALUES (?, 1, NOW(), NULL)
                    ON CONFLICT (ip_address) DO UPDATE SET
                        failed_count = CASE
                            WHEN login_rate_limits.window_started_at <=
                                 NOW() - (?::double precision * INTERVAL '1 second')
                            THEN 1
                            ELSE login_rate_limits.failed_count + 1
                        END,
                        window_started_at = CASE
                            WHEN login_rate_limits.window_started_at <=
                                 NOW() - (?::double precision * INTERVAL '1 second')
                            THEN NOW()
                            ELSE login_rate_limits.window_started_at
                        END,
                        blocked_until = CASE
                            WHEN login_rate_limits.window_started_at <=
                                 NOW() - (?::double precision * INTERVAL '1 second')
                            THEN NULL
                            WHEN login_rate_limits.failed_count + 1 >= ?
                            THEN NOW() + (?::double precision * INTERVAL '1 second')
                            ELSE login_rate_limits.blocked_until
                        END
                    RETURNING failed_count, blocked_until
                    """,
                    (ip, self.window_seconds, self.window_seconds,
                     self.window_seconds, self.max_attempts, self.window_seconds),
                )).fetchone()
        if not row or row[1] is None:
            return False
        blocked_until = row[1]
        now = datetime.now(blocked_until.tzinfo) if blocked_until.tzinfo else datetime.utcnow()
        is_blocked_now = blocked_until > now
        if is_blocked_now and permanent:
            logger.warning("[SECURITY] Permanent ban applied: ip=%s reason=%s", ip, reason)
        return is_blocked_now

    async def ban_permanently(self, ip: str, reason: str = "suspicious_activity") -> bool:
        """Immediately apply a permanent ban to a non-protected IP."""
        if is_protected_ip(ip):
            logger.warning("[SECURITY] Skipped permanent ban for protected IP: ip=%s reason=%s", ip, reason)
            return False
        from app.database import db

        async with db.connect() as connection:
            await connection.execute(
                """
                INSERT INTO login_rate_limits
                    (ip_address, failed_count, window_started_at, blocked_until)
                VALUES (?, ?, NOW(), TIMESTAMP '9999-12-31 00:00:00')
                ON CONFLICT (ip_address) DO UPDATE SET
                    failed_count = GREATEST(login_rate_limits.failed_count + 1, ?),
                    blocked_until = TIMESTAMP '9999-12-31 00:00:00'
                """,
                (ip, self.max_attempts, self.max_attempts),
            )
        logger.warning("[SECURITY] Permanent ban applied: ip=%s reason=%s", ip, reason)
        return True

    async def list_bans(self, limit: int = 200) -> list[dict]:
        """Return currently active (temporary and permanent) IP bans."""
        from app.database import db

        async with db.connect() as connection:
            rows = await (await connection.execute(
                "SELECT ip_address, failed_count, window_started_at, blocked_until "
                "FROM login_rate_limits "
                "WHERE blocked_until IS NOT NULL AND blocked_until > NOW() "
                "ORDER BY blocked_until DESC, failed_count DESC "
                "LIMIT ?",
                (max(1, min(int(limit), 1000)),),
            )).fetchall()
        result: list[dict] = []
        for row in rows:
            blocked_until = row[3]
            permanent = bool(blocked_until and blocked_until.year >= PERMANENT_BAN_YEAR)
            result.append({
                "ip": row[0],
                "failed_count": int(row[1] or 0),
                "window_started_at": row[2].isoformat() if row[2] else None,
                "blocked_until": None if permanent else (blocked_until.isoformat() if blocked_until else None),
                "permanent": permanent,
            })
        return result

    async def unban(self, ip: str) -> None:
        """Remove any temporary or permanent ban for an IP."""
        await self.reset(ip)

    async def get_attempts_left(self, ip: str) -> int:
        """Return the number of failed attempts still available in the window."""
        row = await self._state(ip)
        if not row:
            return self.max_attempts
        started_at = row[2]
        now = datetime.now(started_at.tzinfo) if started_at.tzinfo else datetime.utcnow()
        if (now - started_at).total_seconds() >= self.window_seconds:
            return max(0, self.max_attempts - 1)
        return max(0, self.max_attempts - int(row[0]))

    async def reset(self, ip: str) -> None:
        """Clear all attempts and blocks for an IP (e.g., after successful login)."""
        from app.database import db

        async with db.connect() as connection:
            await connection.execute(
                "DELETE FROM login_rate_limits WHERE ip_address=?", (ip,)
            )


# Global singleton instance
login_limiter = LoginRateLimiter(max_attempts=5, window_seconds=900)


class AdminSessionMiddleware(BaseHTTPMiddleware):
    """Resolve admin sessions from the database and enforce the route boundary."""

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
    MFA_SETUP_PATH = "/admin/security/mfa"

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        path = request.url.path
        if (path != "/admin" and not path.startswith("/admin/")) or path in PUBLIC_ADMIN_STATIC_PATHS:
            return await call_next(request)
        if path == "/admin/login":
            return await call_next(request)
        if path.startswith("/admin/api/internal/"):
            from app.routers._shared.tg_proxies import _internal_token_ok

            if _internal_token_ok(request):
                return await call_next(request)
            return JSONResponse({"error": "требуется авторизация"}, status_code=401)

        client_ip = get_client_ip(request)
        if not is_protected_ip(client_ip):
            try:
                if await login_limiter.is_permanent_ban(client_ip):
                    if path.startswith("/admin/api/") or path.startswith("/admin/static/"):
                        return JSONResponse({"error": "доступ заблокирован навсегда"}, status_code=403)
                    return Response("доступ заблокирован навсегда", status_code=403)
            except Exception as exc:
                logger.error("[ADMIN BAN] Database check failed: %s", type(exc).__name__)

        request.state.admin_session_checked = True
        request.state.admin_session = None
        token = request.cookies.get("session_token")
        if token:
            try:
                from app.database import db

                request.state.admin_session = await db.resolve_session(token)
            except Exception as exc:
                logger.error(
                    "[ADMIN SESSION] Database validation failed: %s", type(exc).__name__
                )

        session = request.state.admin_session
        if not session:
            if path.startswith("/admin/api/") or path.startswith("/admin/static/"):
                if not is_protected_ip(client_ip):
                    try:
                        await login_limiter.record_failed_attempt(
                            client_ip, reason="admin_unauth_probe"
                        )
                    except Exception as exc:
                        logger.error("[ADMIN BAN] Could not record probe: %s", type(exc).__name__)
                return JSONResponse({"error": "требуется авторизация"}, status_code=401)
            if path != "/admin/":
                return RedirectResponse("/admin/", status_code=303)
            return await call_next(request)

        if not session.get("mfa_verified") and not session.get("mfa_enrollment_pending"):
            token = request.cookies.get("session_token", "")
            if token:
                await db.delete_session(token)
            response = (
                JSONResponse({"error": "войдите повторно для настройки MFA"}, status_code=401)
                if path.startswith("/admin/api/")
                else RedirectResponse("/admin/", status_code=303)
            )
            response.delete_cookie(
                "session_token", path="/", secure=True,
                httponly=True, samesite="lax",
            )
            response.delete_cookie(
                "session_token", path="/admin", secure=True,
                httponly=True, samesite="strict",
            )
            return response

        if path == "/admin/" and not session.get("mfa_verified"):
            return RedirectResponse(self.MFA_SETUP_PATH, status_code=303)
        if path == "/admin/" and session.get("mfa_verified"):
            destination = {
                "owner": "/admin/dashboard",
                "admin": "/admin/dashboard",
                "support": "/admin/support",
                "network_operator": "/admin/servers",
                "observer": "/admin/ops",
            }.get(session.get("role"), "/admin/security")
            return RedirectResponse(destination, status_code=303)

        setup_or_logout = (
            path == self.MFA_SETUP_PATH
            and request.method in {"GET", "POST"}
            and session.get("mfa_enrollment_pending")
        ) or (
            path == "/admin/logout" and request.method == "POST"
        )
        if not session.get("mfa_verified") and not setup_or_logout:
            if path.startswith("/admin/api/") or path.startswith("/admin/static/"):
                return JSONResponse({"error": "сначала подтвердите MFA"}, status_code=403)
            return RedirectResponse(self.MFA_SETUP_PATH, status_code=303)

        if session.get("mfa_verified") and path.startswith("/admin/static/") and request.method in self.SAFE_METHODS:
            return await call_next(request)

        if session.get("mfa_verified") and path != "/admin/logout":
            from app.routers._shared.admin import role_allows_path

            if not role_allows_path(session.get("role", ""), request.method, path):
                if path.startswith("/admin/api/"):
                    return JSONResponse(
                        {"error": "недостаточно прав для этого действия"}, status_code=403
                    )
                return Response("недостаточно прав для этого раздела", status_code=403)

        if path.startswith("/admin/api/") and request.method not in self.SAFE_METHODS:
            supplied = request.headers.get("X-CSRF-Token", "")
            if not hmac.compare_digest(str(supplied), str(session.get("csrf") or "")):
                return JSONResponse(
                    {"error": "сессия устарела, обновите страницу"}, status_code=403
                )

        sensitive_read = request.method in self.SAFE_METHODS and is_sensitive_admin_read(path)
        sensitive_action = is_sensitive_admin_action(request.method, path)
        if (
            (sensitive_read or sensitive_action)
            and path != "/admin/security/mfa"
            and session.get("mfa_verified")
            and not _has_recent_admin_step_up(session)
        ):
            if path.startswith("/admin/api/") or path.endswith("/vpn-key") or path.startswith("/admin/client/delete/"):
                referer = urlsplit(request.headers.get("referer", ""))
                if referer.netloc and referer.netloc == request.url.netloc and referer.path.startswith("/admin/"):
                    next_path = referer.path + (f"?{referer.query}" if referer.query else "")
                else:
                    next_path = "/admin/dashboard"
            else:
                next_path = path + (f"?{request.url.query}" if request.url.query else "")
            step_up_url = "/admin/security/step-up?next=" + quote(next_path, safe="")
            if path.startswith("/admin/api/") or path.endswith("/vpn-key"):
                return JSONResponse(
                    {
                        "error": "повторно подтвердите вход для этого действия",
                        "step_up_url": step_up_url,
                    },
                    status_code=428,
                )
            return RedirectResponse(step_up_url, status_code=303)

        audit_action = (
            session is not None
            and path != "/admin/logout"
            and (request.method not in self.SAFE_METHODS or sensitive_read)
        )
        safe_route = ""
        actor_role = str(session.get("role", ""))
        if audit_action:
            from app.routers._shared.admin import safe_admin_route

            safe_route = safe_admin_route(path)
            try:
                await db.append_admin_audit_event(
                    "request_started",
                    actor_user_id=session.get("user_id"),
                    actor_role=actor_role,
                    method=request.method,
                    route=safe_route,
                    client_ip=get_client_ip(request),
                )
            except Exception as exc:
                logger.error("[AUDIT] Could not record admin action: %s", type(exc).__name__)
                return JSONResponse(
                    {"error": "не удалось записать действие в журнал"}, status_code=503
                )

        response = await call_next(request)
        if audit_action:
            try:
                await db.append_admin_audit_event(
                    "request_completed",
                    actor_user_id=session.get("user_id"),
                    actor_role=actor_role,
                    method=request.method,
                    route=safe_route,
                    status_code=response.status_code,
                    client_ip=get_client_ip(request),
                )
            except Exception as exc:
                logger.error("[AUDIT] Could not record admin result: %s", type(exc).__name__)
        return response


def is_sensitive_admin_read(path: str) -> bool:
    """Mark secret disclosures and bulk exports for metadata-only audit."""
    path = path.lower().split("?", 1)[0]
    return (
        path in {"/admin/clients"}
        or path.startswith("/admin/tg-users/")
        or path.startswith("/admin/telemetry")
        or path.startswith("/admin/api/telemetry/")
        or path == "/admin/payments"
        or path == "/admin/api/payments"
        or path in {"/admin/tariffs", "/admin/api/tariffs"}
        or path == "/admin/notifications"
        or path == "/admin/support"
        or path.startswith("/admin/api/support/tickets")
        or path.endswith(".csv")
        or "/export" in path
        or any(
            marker in path
            for marker in ("/vpn-key", "/secret", "/config", "/security/mfa")
        )
    )


def is_sensitive_admin_action(method: str, path: str) -> bool:
    path = urlsplit(path).path
    return method.upper() in {"POST", "PATCH"} and (
        path == "/admin/api/security/staff"
        or path == "/admin/api/tariffs"
        or bool(re.fullmatch(r"/admin/api/notifications/(?:preview|send)", path))
        or path.startswith("/admin/api/security/staff/")
        or bool(re.fullmatch(
            r"/admin/api/users/[^/]+/(?:ban|unblock|reset-keys|attach-client)", path
        ))
        or bool(re.fullmatch(r"/admin/api/tg-users/[^/]+/forget", path))
        or bool(re.fullmatch(
            r"/admin/api/tg-users/[^/]+/happ-devices/[^/]+/(?:revoke|restore)", path
        ))
        or bool(re.fullmatch(
            r"/admin/api/servers/\d+/services/[a-z0-9_-]+/restart", path
        ))
        or bool(re.fullmatch(r"/admin/api/servers/\d+/dns", path))
        or bool(re.fullmatch(r"/admin/api/support/tickets/[^/]+/(?:reply|close)", path))
        or bool(re.fullmatch(r"/admin/api/support/messages/[^/]+/delivery", path))
        or bool(re.fullmatch(r"/admin/client/delete/[^/]+", path))
    )


def _has_recent_admin_step_up(session: dict) -> bool:
    from app.admin_mfa import has_recent_step_up

    return has_recent_step_up(session)
