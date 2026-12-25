import json
from types import SimpleNamespace

import pytest
from fastapi import APIRouter
from starlette.requests import Request

from app.routers.tg import auth
from app.routers.tg.models import TurnstileVerifyBody, TgWebAuthBody
from app.turnstile import (
    GATE_COOKIE,
    GATE_TTL,
    gate_cookie_is_valid,
    issue_gate_cookie,
    verify_token,
)


def _request(path: str, cookie: str | None = None, method: str = "POST") -> Request:
    headers = []
    if cookie:
        headers.append((b"cookie", f"{GATE_COOKIE}={cookie}".encode()))
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("deytt.space", 443),
    })


def test_gate_cookie_rejects_tampering_and_expiry():
    secret = "test-turnstile-secret"
    cookie = issue_gate_cookie(secret, now=1_000)

    assert gate_cookie_is_valid(cookie, secret, now=1_000)
    assert not gate_cookie_is_valid(cookie, "other-secret", now=1_000)
    assert not gate_cookie_is_valid(f"{cookie}x", secret, now=1_000)
    assert not gate_cookie_is_valid("1000.ø" * 1, secret, now=1_000)
    assert not gate_cookie_is_valid(cookie, secret, now=1_001 + GATE_TTL)


@pytest.mark.asyncio
@pytest.mark.parametrize(("result", "hostname", "expected"), [
    ({"success": True, "action": "site_entry", "hostname": "deytt.space"}, "deytt.space", True),
    ({"success": True, "action": "login", "hostname": "deytt.space"}, "deytt.space", False),
    ({"success": True, "action": "site_entry", "hostname": "www.deytt.space"}, "deytt.space", False),
    ({"success": True, "action": "site_entry", "hostname": "attacker.example"}, "attacker.example", False),
])
async def test_siteverify_requires_expected_action_and_hostname(monkeypatch, result, hostname, expected):
    class FakeClient:
        def __init__(self, timeout):
            assert timeout == 5

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, data):
            assert url.endswith("/siteverify")
            assert data == {"secret": "test-secret", "response": "test-token"}
            return SimpleNamespace(is_success=True, json=lambda: result)

    monkeypatch.setattr("app.turnstile.httpx.AsyncClient", FakeClient)
    assert await verify_token("test-token", "test-secret", hostname) is expected


@pytest.mark.asyncio
async def test_verify_endpoint_sets_http_only_host_cookie(monkeypatch):
    router = APIRouter()
    auth.register(router)
    endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/turnstile/verify")
    status_endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/turnstile/status")
    secret = "test-turnstile-secret"
    monkeypatch.setattr(auth.settings, "turnstile_secret", secret)
    monkeypatch.setattr(auth, "check_rate_limit", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(auth, "verify_token", _verified)

    response = await endpoint(TurnstileVerifyBody(response="test-token"), _request("/api/tg/turnstile/verify"))

    assert response.status_code == 200
    cookie_header = response.headers["set-cookie"]
    assert cookie_header.startswith(f"{GATE_COOKIE}=")
    assert "httponly" in cookie_header.lower()
    assert "secure" in cookie_header.lower()
    cookie = cookie_header.split(";", 1)[0].split("=", 1)[1]
    status = await status_endpoint(_request("/api/tg/turnstile/status", cookie, method="GET"))
    assert json.loads(status.body) == {"verified": True}


async def _verified(*_args):
    return True


@pytest.mark.asyncio
async def test_web_auth_rejects_requests_without_gate_cookie(monkeypatch):
    router = APIRouter()
    auth.register(router)
    endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/web-auth")
    monkeypatch.setattr(auth.settings, "turnstile_secret", "test-turnstile-secret")

    response = await endpoint(
        TgWebAuthBody(provider="google", email="user@gmail.com", id_token="unused"),
        _request("/api/tg/web-auth"),
    )

    assert response.status_code == 403
    assert json.loads(response.body) == {"error": "turnstile_required"}
