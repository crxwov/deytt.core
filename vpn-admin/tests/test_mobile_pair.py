"""Security primitives for one-time native Telegram pairing."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter
from starlette.requests import Request

from app.routers.tg import mobile_pair
from app.routers.tg.mobile_pair import challenge_digest, code_digest, normalize_username


def test_username_is_normalized_without_accepting_arbitrary_text():
    assert normalize_username(" @MiXeD_User ") == "mixed_user"
    assert normalize_username("tiny") is None
    assert normalize_username("name with spaces") is None


def test_code_digest_is_bound_to_bot_token_and_challenge():
    token = "123456:TEST-token_not_real"
    expected = code_digest(token, "Abcdefghijklmnopqrstuvwx12345678", "042731")
    assert expected == code_digest(token, "Abcdefghijklmnopqrstuvwx12345678", "042731")
    assert expected != code_digest(token, "otherChallenge0123456789012345", "042731")
    assert expected != code_digest("other-test-token", "Abcdefghijklmnopqrstuvwx12345678", "042731")
    assert challenge_digest("Abcdefghijklmnopqrstuvwx12345678") != "Abcdefghijklmnopqrstuvwx12345678"


class _FakeConnection:
    def __init__(self, matches):
        self.matches = matches
        self.executions = []

    async def execute(self, query, *args):
        self.executions.append((query, args))

    async def fetchval(self, query, *args):
        return 0

    async def fetch(self, query, *args):
        assert "lower(username)=$1" in query
        return self.matches


class _FakePool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return self

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        return None


def _pair_endpoint(action):
    router = APIRouter()
    mobile_pair.register(router)
    return next(route.endpoint for route in router.routes if route.path.endswith(f"/pair/{action}"))


def _pair_start_endpoint():
    return _pair_endpoint("start")


def _pair_check_endpoint():
    return _pair_endpoint("check")


def _request():
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/api/tg/mobile/pair/start",
        "raw_path": b"/api/tg/mobile/pair/start",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 443),
    })


@pytest.mark.asyncio
async def test_pair_check_never_issues_a_session_before_code_verification(monkeypatch):
    from datetime import datetime, timedelta
    from unittest.mock import AsyncMock

    now = datetime.utcnow()
    challenge = "Abcdefghijklmnopqrstuvwx12345678"

    class Connection:
        async def fetchrow(self, query, _digest):
            assert "code_hash" in query and "sent_at" in query
            return {
                "tg_id": 42001,
                "tg_username": "test_user",
                "code_hash": code_digest("test-bot-token", challenge, "042731"),
                "expires_at": now + timedelta(minutes=5),
                "sent_at": now,
                "consumed_at": None,
            }

    connection = Connection()
    monkeypatch.setattr(mobile_pair.db, "_pool", _FakePool(connection))
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    create_session = AsyncMock()
    monkeypatch.setattr(mobile_pair, "_create_session", create_session)
    monkeypatch.setattr(mobile_pair, "_fetch_login_user", AsyncMock(side_effect=AssertionError))

    response = await _pair_check_endpoint()(challenge, _request())
    payload = json.loads(response.body)

    assert response.status_code == 200
    assert payload == {"authenticated": False, "expired": False, "code_required": True}
    create_session.assert_not_awaited()


@pytest.mark.asyncio
async def test_pair_start_sends_code_to_unique_registered_chat_without_returning_code(monkeypatch):
    connection = _FakeConnection([{"tg_id": 42001, "blocked_at": None}])
    monkeypatch.setattr(mobile_pair.db, "_pool", _FakePool(connection))
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(mobile_pair, "get_client_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(mobile_pair, "check_rate_limit", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(mobile_pair.secrets, "token_urlsafe", lambda _size: "Abcdefghijklmnopqrstuvwx12345678")
    sent = []

    async def fake_bot_api(method, payload):
        sent.append((method, payload))
        return {"message_id": 1}

    monkeypatch.setattr(mobile_pair, "_bot_api", fake_bot_api)
    response = await _pair_start_endpoint()(
        mobile_pair.MobilePairStartBody(username="@MiXeD_User"),
        _request(),
    )
    payload = json.loads(response.body)
    inserted = next(args for query, args in connection.executions if "INSERT INTO tg_mobile_pair_challenges" in query)

    assert response.status_code == 200
    assert sent[0][0] == "sendMessage"
    assert sent[0][1]["chat_id"] == 42001
    code = mobile_pair.cabinet_code("test-bot-token", challenge_digest(payload["challenge"]))
    assert code in sent[0][1]["text"]
    assert sent[0][1]["protect_content"] is True
    assert inserted[2] == 42001
    assert inserted[3] == "mixed_user"
    assert inserted[4] == mobile_pair.cabinet_code_digest(
        "test-bot-token", challenge_digest(payload["challenge"]), code
    )
    assert inserted[7] is not None
    assert payload["challenge"] and payload["bot_url"]
    assert payload["delivery"] == "sent"
    assert "code" not in payload


@pytest.mark.asyncio
async def test_pair_start_keeps_manual_start_fallback_when_chat_is_unknown(monkeypatch):
    connection = _FakeConnection([])
    monkeypatch.setattr(mobile_pair.db, "_pool", _FakePool(connection))
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(mobile_pair, "get_client_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(mobile_pair, "check_rate_limit", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(mobile_pair.secrets, "token_urlsafe", lambda _size: "Abcdefghijklmnopqrstuvwx12345678")
    sent = []

    async def fake_bot_api(method, payload):
        sent.append((method, payload))

    monkeypatch.setattr(mobile_pair, "_bot_api", fake_bot_api)
    response = await _pair_start_endpoint()(
        mobile_pair.MobilePairStartBody(username="new_user"),
        _request(),
    )
    payload = json.loads(response.body)
    inserted = next(args for query, args in connection.executions if "INSERT INTO tg_mobile_pair_challenges" in query)

    assert response.status_code == 200
    assert sent == []
    assert inserted[2:5] == (None, None, None)
    assert inserted[7] is None
    assert payload["bot_url"].endswith(f"start=app_{payload['challenge']}")
    assert payload["delivery"] == "start_required"


@pytest.mark.asyncio
async def test_pair_start_keeps_code_available_after_bot_delivery_failure(monkeypatch):
    connection = _FakeConnection([{"tg_id": 42001, "blocked_at": None}])
    monkeypatch.setattr(mobile_pair.db, "_pool", _FakePool(connection))
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(mobile_pair, "get_client_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(mobile_pair, "check_rate_limit", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(mobile_pair.secrets, "token_urlsafe", lambda _size: "Abcdefghijklmnopqrstuvwx12345678")

    async def failed_bot_api(_method, _payload):
        raise RuntimeError("bot chat unavailable")

    monkeypatch.setattr(mobile_pair, "_bot_api", failed_bot_api)
    response = await _pair_start_endpoint()(
        mobile_pair.MobilePairStartBody(username="known_user"),
        _request(),
    )

    assert response.status_code == 200
    assert all("SET tg_id=NULL" not in query for query, _args in connection.executions)
    assert json.loads(response.body)["delivery"] == "cabinet"


@pytest.mark.asyncio
@pytest.mark.parametrize("secret", ["", "test-turnstile-secret"])
async def test_native_pairing_needs_no_browser_cookie_or_captcha_service(monkeypatch, secret):
    connection = _FakeConnection([])
    monkeypatch.setattr(mobile_pair.db, "_pool", _FakePool(connection))
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(mobile_pair.settings, "turnstile_secret", secret)
    monkeypatch.setattr(mobile_pair, "check_rate_limit", lambda *_args, **_kwargs: True)

    response = await _pair_start_endpoint()(
        mobile_pair.MobilePairStartBody(username="test_user"), _request(),
    )

    assert response.status_code == 200
    payload = json.loads(response.body)
    assert payload["delivery"] == "start_required"
    assert "challenge" in payload and "token" not in payload


@pytest.mark.asyncio
@pytest.mark.parametrize("browser_header", [b"origin", b"sec-fetch-mode", b"sec-fetch-site"])
@pytest.mark.parametrize(("secret", "status", "error"), [
    ("", 503, "turnstile_unavailable"),
    ("test-turnstile-secret", 403, "turnstile_required"),
])
async def test_browser_pairing_still_requires_captcha(monkeypatch, secret, status, error, browser_header):
    monkeypatch.setattr(mobile_pair.settings, "turnstile_secret", secret)
    scope = dict(_request().scope)
    scope["headers"] = [(browser_header, b"https://deytt.space")]
    response = await _pair_start_endpoint()(
        mobile_pair.MobilePairStartBody(username="test_user"), Request(scope),
    )
    assert response.status_code == status
    assert json.loads(response.body) == {"error": error}


@pytest.mark.asyncio
async def test_native_and_browser_pairing_share_the_existing_rate_limit(monkeypatch):
    from app.turnstile import GATE_COOKIE, issue_gate_cookie

    secret = "test-turnstile-secret"
    monkeypatch.setattr(mobile_pair.settings, "turnstile_secret", secret)
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    calls = []

    def deny(ip, key, **limits):
        calls.append((ip, key, limits))
        return False

    monkeypatch.setattr(mobile_pair, "check_rate_limit", deny)
    for browser in (False, True):
        scope = dict(_request().scope)
        scope["headers"] = [(b"cookie", f"{GATE_COOKIE}={issue_gate_cookie(secret)}".encode())]
        if browser:
            scope["headers"].append((b"origin", b"https://deytt.space"))
        response = await _pair_start_endpoint()(
            mobile_pair.MobilePairStartBody(username="test_user"), Request(scope),
        )
        assert response.status_code == 429
        assert json.loads(response.body) == {"error": "rate_limited"}
    assert len(calls) == 2
    assert calls[0] == calls[1]
    assert calls[0][1:] == ("tg_mobile_pair_start", {"limit": 15, "period": 300})


@pytest.mark.asyncio
@pytest.mark.parametrize("account_id,bot_fails", [
    (42001, False), (42001, True), (1_000_000_000_000_001, False), (6_000_000_000_000_001, False),
])
async def test_cabinet_duplicates_the_app_code_and_allows_one_redemption(monkeypatch, account_id, bot_fails):
    from app.telegram_webapp import hash_session_token

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    user = {"tg_id": account_id, "blocked_at": None, "access_type": "none", "sub_token": None}
    sessions = {
        hash_session_token("owner"): {
            "tg_id": account_id,
            "expires_at": now + timedelta(days=365),
            "auth_method": "telegram" if account_id == 42001 else (
                "google" if account_id < 6_000_000_000_000_000 else "guest_checkout"
            ),
            "blocked_at": None,
        },
        hash_session_token("other"): {
            "tg_id": 59999,
            "expires_at": now + timedelta(days=365),
            "auth_method": "telegram",
            "blocked_at": None,
        },
    }

    class Connection(_FakeConnection):
        challenge = None

        def transaction(self):
            return _FakePool(self)

        async def execute(self, query, *args):
            await super().execute(query, *args)
            if "INSERT INTO tg_mobile_pair_challenges" in query:
                self.challenge = dict(zip(
                    ("challenge_hash", "username_hint", "tg_id", "tg_username",
                     "code_hash", "created_at", "expires_at", "sent_at"), args,
                ), consumed_at=None, failed_attempts=0)
            elif "SET consumed_at" in query:
                self.challenge["consumed_at"] = args[1]
            elif "INSERT INTO tg_app_sessions" in query:
                sessions[args[0]] = {
                    "tg_id": args[1], "expires_at": args[4], "auth_method": args[5], "blocked_at": None,
                }
            elif "INSERT INTO user_claim_history" in query:
                user.update(
                    access_type="trial", trial_used_at=now,
                    subscription_expires_at=now + timedelta(hours=24), sub_token=args[1],
                )

        async def fetchrow(self, query, *args):
            if "FROM tg_app_sessions" in query:
                return sessions.get(args[0])
            if "FROM tg_users" in query:
                return user if args[0] == account_id else None
            if "WHERE tg_id=$1" in query:
                if self.challenge and args[0] == self.challenge["tg_id"]:
                    return self.challenge
                return None
            assert args == (self.challenge["challenge_hash"],)
            return self.challenge

    def cabinet_request(token):
        scope = dict(_request().scope)
        scope["headers"] = [(b"x-tg-app-token", token.encode())]
        return Request(scope)

    connection = Connection([{"tg_id": account_id, "blocked_at": None}])
    monkeypatch.setattr(mobile_pair.db, "_pool", _FakePool(connection))
    monkeypatch.setattr(mobile_pair.settings, "bot_token", "test-bot-token")
    monkeypatch.setattr(mobile_pair, "_utcnow", lambda: now)
    monkeypatch.setattr(mobile_pair, "check_rate_limit", lambda *_args, **_kwargs: True)
    bot = AsyncMock(side_effect=RuntimeError if bot_fails else None)
    monkeypatch.setattr(mobile_pair, "_bot_api", bot)
    monkeypatch.setattr(
        mobile_pair, "_profile_response",
        AsyncMock(side_effect=lambda account, **_: {"profile": {
            "access_type": account["access_type"], "sub_token": account["sub_token"],
        }}),
    )

    cabinet = _pair_endpoint("cabinet")
    assert (await cabinet(_request())).status_code == 401
    query_request = Request(dict(_request().scope, query_string=b"token=owner"))
    assert (await cabinet(query_request)).status_code == 401
    before = json.loads((await cabinet(cabinet_request("owner"))).body)
    assert before["code"] is None
    start = await _pair_start_endpoint()(
        mobile_pair.MobilePairStartBody(username=before["username"] if account_id > 42001 else "known_user"),
        _request(),
    )
    started = json.loads(start.body)
    assert "code" not in started
    assert started["delivery"] == ("sent" if account_id == 42001 and not bot_fails else "cabinet")
    result = await cabinet(cabinet_request("owner"))
    assert result.headers["cache-control"] == "no-store"
    code = json.loads(result.body)["code"]
    assert len(code) == 6 and code.isascii() and code.isdigit()
    if account_id == 42001:
        assert code in bot.await_args.args[1]["text"]
    else:
        bot.assert_not_awaited()
    assert json.loads((await cabinet(cabinet_request("other"))).body)["code"] is None
    now += timedelta(minutes=5)
    assert json.loads((await cabinet(cabinet_request("owner"))).body)["code"] is None
    now -= timedelta(seconds=1)
    body = mobile_pair.MobilePairVerifyBody(challenge=started["challenge"], code=code)
    verify = _pair_endpoint("verify")
    signed_in = await verify(body, _request())
    assert signed_in.status_code == 200
    signed_in_payload = json.loads(signed_in.body)
    profile = signed_in_payload["profile"]
    if account_id >= 6_000_000_000_000_000:
        assert profile == {"access_type": "none", "sub_token": None}
    else:
        assert profile["access_type"] == "trial"
        assert profile["sub_token"]
    session_token = signed_in_payload["token"]
    assert await mobile_pair._resolve_session(session_token) == account_id
    assert (await verify(body, _request())).status_code == 400
    assert json.loads((await cabinet(cabinet_request("owner"))).body)["code"] is None
