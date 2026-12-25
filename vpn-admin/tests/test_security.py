from types import SimpleNamespace

import pytest
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.security import get_client_ip


def _request(peer: str, **headers):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer),
        headers=headers,
    )


def test_client_ip_uses_rightmost_valid_forwarded_address():
    request = _request(
        "127.0.0.1",
        **{"x-forwarded-for": "198.51.100.10, 203.0.113.7"},
    )

    assert get_client_ip(request) == "203.0.113.7"


def test_client_ip_ignores_forwarding_headers_from_public_peer():
    request = _request(
        "198.51.100.20",
        **{"x-forwarded-for": "203.0.113.7", "x-real-ip": "203.0.113.8"},
    )

    assert get_client_ip(request) == "198.51.100.20"


@pytest.mark.asyncio
async def test_admin_api_responses_are_not_cached():
    from app.security import SecurityHeadersMiddleware

    request = Request({
        "type": "http", "method": "GET", "scheme": "https",
        "path": "/admin/client/12/vpn-key", "headers": [], "query_string": b"",
    })

    async def call_next(_request):
        return JSONResponse({"key": "secret"})

    async def app(_scope, _receive, _send):
        return None

    response = await SecurityHeadersMiddleware(app).dispatch(request, call_next)

    assert response.headers["cache-control"] == "no-store"


def _http_request(path: str, *, method: str = "GET", headers: list[tuple[bytes, bytes]] | None = None):
    return Request({
        "type": "http",
        "method": method,
        "scheme": "https",
        "path": path,
        "headers": headers or [],
        "query_string": b"",
    })


async def _noop_app(_scope, _receive, _send):
    return None


@pytest.mark.asyncio
async def test_admin_static_requires_session_for_internal_assets():
    from app.security import AdminSessionMiddleware

    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return JSONResponse({"ok": True})

    response = await AdminSessionMiddleware(_noop_app).dispatch(
        _http_request("/admin/static/js/dashboard.js"), call_next
    )

    assert response.status_code == 401
    assert not called


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "/admin/static/js/login.js",
        "/admin/static/css/marketing_landing.css",
    ],
)
async def test_public_admin_static_assets_allow_unauthenticated(path):
    from app.security import AdminSessionMiddleware

    async def call_next(_request):
        return JSONResponse({"ok": True})

    response = await AdminSessionMiddleware(_noop_app).dispatch(
        _http_request(path), call_next
    )

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_admin_static_allows_authenticated_non_owner_role(monkeypatch):
    from app import database
    from app.security import AdminSessionMiddleware

    async def fake_resolve(_token):
        return {"role": "support", "mfa_verified": True}

    monkeypatch.setattr(database.db, "resolve_session", fake_resolve)

    async def call_next(_request):
        return JSONResponse({"ok": True})

    response = await AdminSessionMiddleware(_noop_app).dispatch(
        _http_request(
            "/admin/static/js/dashboard.js",
            headers=[(b"cookie", b"session_token=test-token")],
        ),
        call_next,
    )

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_admin_static_cache_control_distinguishes_public_and_private():
    from app.security import SecurityHeadersMiddleware

    async def call_next(_request):
        return JSONResponse({"ok": True})

    mw = SecurityHeadersMiddleware(_noop_app)
    private_resp = await mw.dispatch(_http_request("/admin/static/js/dashboard.js"), call_next)
    public_resp = await mw.dispatch(_http_request("/admin/static/js/login.js"), call_next)

    assert private_resp.headers["cache-control"] == "private, max-age=300"
    assert public_resp.headers["cache-control"].startswith("public, ")


def test_admin_login_dummy_hash_matches_production_bcrypt_cost():
    from app.routers.clients import auth

    assert auth._DUMMY_PASSWORD_HASH.startswith(b"$2b$12$")


def test_is_protected_ip_guards_loopback_unknown_and_allowlist(monkeypatch):
    from app.config import settings
    from app.security import is_protected_ip

    monkeypatch.setattr(settings, "admin_ban_allowlist", "198.51.100.10, 203.0.113.0/24")

    assert is_protected_ip("127.0.0.1") is True
    assert is_protected_ip("::1") is True
    assert is_protected_ip("unknown") is True
    assert is_protected_ip("") is True
    assert is_protected_ip("198.51.100.10") is True
    assert is_protected_ip("203.0.113.42") is True
    assert is_protected_ip("192.0.2.55") is False


@pytest.mark.asyncio
async def test_admin_middleware_blocks_permanently_banned_ip(monkeypatch):
    from app import security

    async def fake_is_perm(ip):
        return ip == "192.0.2.99"

    monkeypatch.setattr(security.login_limiter, "is_permanent_ban", fake_is_perm)

    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return JSONResponse({"ok": True})

    req = Request({
        "type": "http",
        "method": "GET",
        "scheme": "https",
        "path": "/admin/api/users",
        "headers": [],
        "query_string": b"",
        "client": ("192.0.2.99", 54321),
    })

    resp = await security.AdminSessionMiddleware(_noop_app).dispatch(req, call_next)
    assert resp.status_code == 403
    assert not called


@pytest.mark.asyncio
async def test_admin_middleware_records_unauth_probe_for_public_ip(monkeypatch):
    from app import security

    recorded = []

    async def fake_is_perm(_ip):
        return False

    async def fake_record(ip, *, reason="login_failed"):
        recorded.append((ip, reason))
        return False

    monkeypatch.setattr(security.login_limiter, "is_permanent_ban", fake_is_perm)
    monkeypatch.setattr(security.login_limiter, "record_failed_attempt", fake_record)

    async def call_next(_request):
        return JSONResponse({"ok": True})

    req = Request({
        "type": "http",
        "method": "GET",
        "scheme": "https",
        "path": "/admin/static/js/dashboard.js",
        "headers": [],
        "query_string": b"",
        "client": ("192.0.2.77", 54321),
    })

    resp = await security.AdminSessionMiddleware(_noop_app).dispatch(req, call_next)
    assert resp.status_code == 401
    assert recorded == [("192.0.2.77", "admin_unauth_probe")]
