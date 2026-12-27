import asyncio
import json
from collections import defaultdict

import pytest
from fastapi import APIRouter
from starlette.requests import Request

from app.routers.tg import auth, promo
from app.routers._shared import operations
from app.routers.tg.models import EmailVerifyCodeBody
from app.turnstile import GATE_COOKIE, issue_gate_cookie


def request(path, secret="gate"):
    return Request({"type": "http", "method": "POST", "path": path,
                    "headers": [(b"cookie", f"{GATE_COOKIE}={issue_gate_cookie(secret)}".encode())],
                    "client": ("198.51.100.2", 1000)})


@pytest.mark.asyncio
async def test_public_promo_check_hides_non_discount_and_limits_guesses(monkeypatch):
    monkeypatch.setattr(operations, "rate_limits", defaultdict(list))
    monkeypatch.setattr(operations, "_rate_limit_periods", {})
    class Conn:
        async def fetchrow(self, _query, value):
            if value == "hidden":
                return {"is_active": True, "reward_type": "unlimited", "max_uses": None}
            if value == "valid":
                return {"is_active": True, "reward_type": "discount", "max_uses": None,
                        "discount_percent": 10}
            return None

    class Acquire:
        async def __aenter__(self): return Conn()
        async def __aexit__(self, *_args): pass

    class Pool:
        def acquire(self): return Acquire()

    monkeypatch.setattr(promo.db, "_pool", Pool())
    router = APIRouter()
    promo.register(router)
    endpoint = next(r.endpoint for r in router.routes if r.path == "/api/tg/promo/check")
    r = request("/api/tg/promo/check")
    async def check(code):
        return await endpoint(code=code, r=r)
    valid = await check("valid")
    hidden = await check("hidden")
    missing = await check("missing")
    assert json.loads(valid.body)["discount_percent"] == 10
    assert (hidden.status_code, hidden.body) == (missing.status_code, missing.body)
    responses = [await check("missing") for _ in range(10)]
    assert any(response.status_code == 429 for response in responses)


@pytest.mark.asyncio
async def test_public_promo_check_has_a_shared_limit_across_ips(monkeypatch):
    monkeypatch.setattr(operations, "rate_limits", defaultdict(list))
    monkeypatch.setattr(operations, "_rate_limit_periods", {})
    address = iter(str(i) for i in range(151))
    monkeypatch.setattr(promo, "get_client_ip", lambda _request: next(address))
    router = APIRouter()
    promo.register(router)
    endpoint = next(r.endpoint for r in router.routes if r.path == "/api/tg/promo/check")
    responses = [await endpoint(code="!", r=request("/api/tg/promo/check")) for _ in range(151)]
    assert [response.status_code for response in responses] == [404] * 150 + [429]


@pytest.mark.asyncio
@pytest.mark.parametrize("code,count,expected", [
    ("123456", 2, [200, 400]),
    ("000000", 10, [400] * 5 + [429] + [400] * 4),
])
async def test_email_code_cannot_be_consumed_twice_concurrently(monkeypatch, code, count, expected):
    state = {"used": False, "attempts": 0}
    lock = asyncio.Lock()

    class Transaction:
        async def __aenter__(self): await lock.acquire()
        async def __aexit__(self, *_args): lock.release()

    class Conn:
        def transaction(self): return Transaction()
        async def fetchval(self, query, *_args):
            if "COALESCE(SUM(attempts), 0)" in query:
                return 0
            return None
        async def fetchrow(self, query, *args):
            if "SELECT id, attempts, tg_id FROM email_verification_codes" in query:
                assert "FOR UPDATE" in query
                result = None if state["used"] else {"id": 1, "attempts": state["attempts"], "tg_id": None}
                await asyncio.sleep(0.01)
                return result
            if "SELECT 1 FROM email_verification_codes" in query:
                return {"ok": 1} if args[1] == "123456" else None
            if "SELECT tg_id FROM tg_users" in query:
                return {"tg_id": 1}
            raise AssertionError(query)
        async def execute(self, query, *_args):
            if "SET used_at" in query: state["used"] = True
            elif "SET attempts" in query: state["attempts"] += 1
            else: raise AssertionError(query)

    class Acquire:
        async def __aenter__(self): return Conn()
        async def __aexit__(self, *_args): pass

    class Pool:
        def acquire(self): return Acquire()

    monkeypatch.setattr(auth.db, "_pool", Pool())
    monkeypatch.setattr(auth.settings, "turnstile_secret", "gate")
    monkeypatch.setattr(auth, "check_rate_limit", lambda *_args, **_kw: True)
    monkeypatch.setattr(auth, "_fetch_login_user", lambda *_args, **_kw: asyncio.sleep(0, result={"blocked_at": None}))
    monkeypatch.setattr(auth, "_create_session", lambda *_args, **_kw: asyncio.sleep(0, result="session"))
    monkeypatch.setattr(auth, "_profile_response", lambda *_args, **_kw: asyncio.sleep(0, result={}))
    router = APIRouter()
    auth.register(router)
    endpoint = next(r.endpoint for r in router.routes if r.path == "/api/tg/email/verify-code")
    body = EmailVerifyCodeBody(email="test@example.com", code=code, purpose="login")
    responses = await asyncio.gather(*(endpoint(body, request("/api/tg/email/verify-code")) for _ in range(count)))
    assert sorted(response.status_code for response in responses) == sorted(expected)
    assert state["attempts"] <= 5


@pytest.mark.asyncio
@pytest.mark.parametrize("session_owner,status", [(7, 200), (8, 400)])
async def test_email_link_code_is_bound_to_session_owner(monkeypatch, session_owner, status):
    class Transaction:
        async def __aenter__(self): pass
        async def __aexit__(self, *_args): pass

    class Conn:
        def transaction(self): return Transaction()
        async def fetchval(self, query, *_args):
            if "COALESCE(SUM(attempts), 0)" in query:
                return 0
            return None
        async def fetchrow(self, query, *_args):
            if "SELECT id, attempts, tg_id" in query:
                assert "FOR UPDATE" in query
                return {"id": 1, "attempts": 0, "tg_id": 7}
            assert "SELECT 1 FROM email_verification_codes" in query
            return {"ok": 1}
        async def execute(self, *_args): pass

    class Acquire:
        async def __aenter__(self): return Conn()
        async def __aexit__(self, *_args): pass

    class Pool:
        def acquire(self): return Acquire()

    monkeypatch.setattr(auth.db, "_pool", Pool())
    monkeypatch.setattr(auth, "check_rate_limit", lambda *_args, **_kw: True)
    monkeypatch.setattr(auth, "_resolve_session", lambda *_args: asyncio.sleep(0, result=session_owner))
    monkeypatch.setattr(auth, "_fetch_user", lambda *_args, **_kw: asyncio.sleep(0, result={"tg_id": 7}))
    monkeypatch.setattr(auth, "_profile_response", lambda *_args, **_kw: asyncio.sleep(0, result={"profile": {}}))
    router = APIRouter()
    auth.register(router)
    endpoint = next(r.endpoint for r in router.routes if r.path == "/api/tg/email/verify-code")
    body = EmailVerifyCodeBody(email="test@example.com", code="123456", purpose="link")
    response = await endpoint(body, request("/api/tg/email/verify-code"))
    assert response.status_code == status


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tg_id,promo_code,redeem_result,expect_notification",
    [
        (12345, "SAMPLEPROMO2026", {"ok": True, "result": "promo_applied_days"}, True),
        (promo.TELEGRAM_TG_ID_MAX + 1, "SAMPLEPROMO2026", {"ok": True, "result": "promo_applied_days"}, False),
        (12345, "SAMPLEPROMO2026", {"ok": False, "error": "promo_invalid"}, False),
        (12345, "OTHER", {"ok": True, "result": "promo_applied_days"}, False),
    ],
)
async def test_tg_promo_samplepromo2026_sends_notification_only_to_telegram_on_success(
    monkeypatch, tg_id, promo_code, redeem_result, expect_notification,
):
    from app.routers.tg.models import PromoBody

    sent = []

    async def fake_require_tg_id(_r):
        return tg_id, None

    async def fake_fetch_user(_tg_id):
        return {"tg_id": tg_id, "blocked_at": None}

    async def fake_redeem(_tg_id, _code):
        return dict(redeem_result)

    async def fake_profile(_user):
        return {"profile": {}}

    async def fake_bot_api(method, payload):
        sent.append((method, payload))

    monkeypatch.setattr(promo, "_require_tg_id", fake_require_tg_id)
    monkeypatch.setattr(promo, "_fetch_user", fake_fetch_user)
    monkeypatch.setattr(promo, "_redeem_promo", fake_redeem)
    monkeypatch.setattr(promo, "_profile_response", fake_profile)
    monkeypatch.setattr(promo, "_bot_api", fake_bot_api)

    router = APIRouter()
    promo.register(router)
    endpoint = next(r.endpoint for r in router.routes if r.path == "/api/tg/promo")
    response = await endpoint(PromoBody(code=promo_code), request("/api/tg/promo"))
    assert response.status_code == 200

    expected_text = "promo activated"
    if expect_notification:
        assert sent == [("sendMessage", {"chat_id": tg_id, "text": expected_text})]
    else:
        assert sent == []
