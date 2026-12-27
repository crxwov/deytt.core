import asyncio
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from fastapi import APIRouter
from starlette.requests import Request

from app.routers.tg import auth
from app.routers.tg import session
from app.routers.tg.models import EmailSendCodeBody, EmailVerifyCodeBody, TgWebAuthBody
from app.turnstile import GATE_COOKIE, issue_gate_cookie


def _gated_request(path: str, secret: str) -> Request:
    return Request({
        "type": "http", "method": "POST", "path": path,
        "headers": [(b"cookie", f"{GATE_COOKIE}={issue_gate_cookie(secret)}".encode())],
        "client": ("127.0.0.1", 12345),
    })


@pytest.fixture
def google_token_factory(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    client_id = "test-google-client.apps.googleusercontent.com"
    monkeypatch.setattr(auth.settings, "google_client_id", client_id, raising=False)
    monkeypatch.setattr(
        auth._google_jwks,
        "get_signing_key_from_jwt",
        lambda _token: SimpleNamespace(key=public_key),
    )

    def issue(**overrides):
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com",
            "aud": client_id,
            "sub": "google-user-999",
            "email": "telegram_owner@gmail.com",
            "email_verified": True,
            "iat": now,
            "exp": now + 60,
        }
        claims.update(overrides)
        return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test"})

    return issue


@pytest.mark.asyncio
async def test_google_auth_links_to_existing_telegram_account_when_email_matches(
    google_token_factory, monkeypatch,
):
    router = APIRouter()
    auth.register(router)
    endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/web-auth")
    monkeypatch.setattr(auth, "check_rate_limit", lambda *_args, **_kwargs: True)
    gate_secret = "test-turnstile-secret"
    monkeypatch.setattr(auth.settings, "turnstile_secret", gate_secret)

    telegram_tg_id = 123456789
    mock_db = {
        "tg_users": {
            telegram_tg_id: {
                "tg_id": telegram_tg_id,
                "username": "alex",
                "first_name": "Alex",
                "email": "telegram_owner@gmail.com",
                "registered_at": None,
                "lang": "ru",
                "ui_theme": "theme3",
                "access_type": "premium",
                "sub_token": "sub123",
                "blocked_at": None,
                "subscription_expires_at": None,
                "subscription_tariff_code": "ultra",
                "subscription_device_limit": 10,
                "subscription_unlimited_devices": True,
                "subscription_traffic_limit_bytes": None,
                "subscription_traffic_used_bytes": 0,
                "subscription_started_at": None,
                "last_activity": None,
                "onboarding_completed_at": None,
                "promo_discount_percent": 0,
                "promo_discount_expires_at": None,
            }
        }
    }

    class MockConn:
        async def fetchrow(self, query, *args):
            if "SELECT tg_id FROM tg_users WHERE lower(email)" in query:
                email = args[0]
                for u in mock_db["tg_users"].values():
                    if u.get("email") and u["email"].lower() == email.lower():
                        return {"tg_id": u["tg_id"]}
                return None
            if "FROM clients" in query or "FROM client_traffic_counters" in query:
                return None
            if "FROM tg_users WHERE tg_id=$1" in query:
                return mock_db["tg_users"].get(args[0])
            return None

        async def fetchval(self, query, *args):
            if "SELECT COUNT(*)" in query or "SELECT COALESCE" in query:
                return 0
            if "SELECT 1 FROM tg_users WHERE tg_id=$1" in query:
                return 1 if args[0] in mock_db["tg_users"] else None
            return None

        async def fetch(self, *_args):
            return []

        async def execute(self, *_args):
            return None

    class MockPool:
        def acquire(self):
            class MockAcquire:
                async def __aenter__(self):
                    return MockConn()

                async def __aexit__(self, *_args):
                    return None
            return MockAcquire()

    monkeypatch.setattr(auth.db, "_pool", MockPool())
    monkeypatch.setattr(session.db, "_pool", MockPool())
    monkeypatch.setattr(auth, "_create_session", lambda tg_id, *args, **_kw: asyncio.sleep(0, result=f"session-{tg_id}"))

    token = google_token_factory(email="telegram_owner@gmail.com")
    request = _gated_request("/api/tg/web-auth", gate_secret)

    resp = await endpoint(
        TgWebAuthBody(provider="google", email="telegram_owner@gmail.com", id_token=token),
        request,
    )
    assert resp.status_code == 200
    import json
    data = json.loads(resp.body.decode("utf-8"))
    assert data["token"] == f"session-{telegram_tg_id}"
    assert data["profile"]["tg_id"] == telegram_tg_id
    assert data["profile"]["email"] == "telegram_owner@gmail.com"
    assert data["profile"]["subscription"]["access_type"] == "premium"
    assert data["profile"]["sub_token"] == "sub123"


@pytest.mark.asyncio
@pytest.mark.parametrize("already_claimed", [False, True])
async def test_email_send_and_verify_code(monkeypatch, already_claimed):
    router = APIRouter()
    auth.register(router)
    send_endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/email/send-code")
    verify_endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/email/verify-code")
    monkeypatch.setattr(auth, "check_rate_limit", lambda *_args, **_kwargs: True)
    gate_secret = "test-turnstile-secret"
    monkeypatch.setattr(auth.settings, "turnstile_secret", gate_secret)

    stored_codes = []
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    trial_claimed = already_claimed
    user_account = {
        "tg_id": 555,
        "username": "tester",
        "first_name": "Tester",
        "email": "test@gmail.com",
        "registered_at": None,
        "lang": "ru",
        "ui_theme": "theme3",
        "access_type": "none",
        "sub_token": None,
        "blocked_at": None,
        "subscription_expires_at": None,
        "subscription_tariff_code": None,
        "subscription_device_limit": 0,
        "subscription_unlimited_devices": False,
        "subscription_traffic_limit_bytes": None,
        "subscription_traffic_used_bytes": 0,
        "subscription_started_at": None,
        "last_activity": None,
        "onboarding_completed_at": None,
        "promo_discount_percent": 0,
        "promo_discount_expires_at": None,
    }

    class MockConn:
        def transaction(self):
            class Transaction:
                async def __aenter__(self): pass
                async def __aexit__(self, *_args): pass
            return Transaction()

        async def fetchrow(self, query, *args):
            if "FROM email_verification_codes" in query:
                if "SELECT 1" in query:
                    # check_match
                    code = args[1]
                    for item in stored_codes:
                        if item["code"] == code and not item["used"]:
                            return {"1": 1}
                    return None
                # latest row
                for item in reversed(stored_codes):
                    if not item["used"]:
                        return {"id": item["id"], "attempts": item["attempts"], "tg_id": item["tg_id"]}
                return None
            if "SELECT tg_id FROM tg_users WHERE lower(email)" in query:
                if user_account["email"].lower() == args[0].lower():
                    return {"tg_id": user_account["tg_id"]}
                return None
            if "FROM tg_users WHERE tg_id=$1" in query:
                return user_account if args[0] == user_account["tg_id"] else None
            return None

        async def fetchval(self, query, *args):
            if "SELECT 1 FROM tg_users WHERE lower(email)" in query:
                return 1 if user_account["email"].lower() == args[0].lower() else None
            return 0

        async def fetch(self, *_args):
            return []

        async def execute(self, query, *args):
            nonlocal trial_claimed
            if "INSERT INTO email_verification_codes" in query:
                stored_codes.append({
                    "id": len(stored_codes) + 1,
                    "email": args[0],
                    "code": args[1],
                    "tg_id": args[2],
                    "purpose": args[3],
                    "attempts": 0,
                    "used": False,
                })
            elif "UPDATE email_verification_codes SET used_at = NOW()" in query:
                for item in stored_codes:
                    item["used"] = True
            elif "INSERT INTO user_claim_history" in query:
                assert args[0] == user_account["tg_id"]
                if not trial_claimed:
                    trial_claimed = True
                    user_account.update(
                        access_type="trial", trial_used_at=now,
                        subscription_expires_at=now + timedelta(hours=24),
                        subscription_device_limit=1, sub_token=args[1],
                    )
            return "OK"

    class MockPool:
        def acquire(self):
            class MockAcquire:
                async def __aenter__(self):
                    return MockConn()

                async def __aexit__(self, *_args):
                    return None
            return MockAcquire()

    monkeypatch.setattr(auth.db, "_pool", MockPool())
    monkeypatch.setattr(session.db, "_pool", MockPool())
    monkeypatch.setattr(auth, "_create_session", lambda tg_id, *args, **_kw: asyncio.sleep(0, result=f"session-{tg_id}"))
    monkeypatch.setattr(auth, "send_verification_code", lambda *_args, **_kw: asyncio.sleep(0, result=True))

    request = _gated_request("/api/tg/email/send-code", gate_secret)

    # 1. Send code
    send_resp = await send_endpoint(EmailSendCodeBody(email="test@gmail.com", purpose="login"), request)
    assert send_resp["ok"] is True
    assert len(stored_codes) == 1
    sent_code = stored_codes[0]["code"]

    # 2. Verify with wrong code
    wrong_code = "000000" if sent_code != "000000" else "000001"
    verify_bad = await verify_endpoint(EmailVerifyCodeBody(email="test@gmail.com", code=wrong_code, purpose="login"), request)
    assert verify_bad.status_code == 400
    assert user_account["access_type"] == "none"

    # 3. Verify with correct code
    verify_good = await verify_endpoint(EmailVerifyCodeBody(email="test@gmail.com", code=sent_code, purpose="login"), request)
    assert verify_good.status_code == 200
    import json
    data = json.loads(verify_good.body.decode("utf-8"))
    assert data["token"] == "session-555"
    assert data["profile"]["email"] == "test@gmail.com"
    assert data["profile"]["subscription"]["active"] is not already_claimed
    assert data["profile"]["subscription"]["access_type"] == ("none" if already_claimed else "trial")
    assert data["profile"]["subscription"]["device_limit"] == (0 if already_claimed else 1)
    assert bool(data["profile"]["sub_token"]) is not already_claimed

    await send_endpoint(EmailSendCodeBody(email="test@gmail.com", purpose="login"), request)
    signed_in_again = await verify_endpoint(
        EmailVerifyCodeBody(email="test@gmail.com", code=stored_codes[-1]["code"], purpose="login"), request,
    )
    assert json.loads(signed_in_again.body)["profile"] == data["profile"]


@pytest.mark.asyncio
async def test_email_send_and_verify_per_email_limits_and_daily_cap(monkeypatch):
    router = APIRouter()
    auth.register(router)
    send_endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/email/send-code")
    verify_endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/email/verify-code")
    gate_secret = "test-turnstile-secret"
    monkeypatch.setattr(auth.settings, "turnstile_secret", gate_secret)
    monkeypatch.setattr(auth, "send_verification_code", lambda *_args, **_kw: asyncio.sleep(0, result=True))

    from app.routers._shared import operations
    operations.rate_limits.clear()
    daily_failed = 0

    class MockConn:
        def transaction(self):
            class Transaction:
                async def __aenter__(self):
                    pass

                async def __aexit__(self, *_args):
                    pass
            return Transaction()

        async def fetchval(self, query, *_args):
            if "COALESCE(SUM(attempts), 0)" in query:
                return daily_failed
            return 1

        async def fetchrow(self, *_args):
            return {"id": 1, "attempts": 0, "tg_id": 555}

        async def execute(self, *_args):
            return "OK"

    class MockPool:
        def acquire(self):
            class MockAcquire:
                async def __aenter__(self):
                    return MockConn()

                async def __aexit__(self, *_args):
                    return None
            return MockAcquire()

    monkeypatch.setattr(auth.db, "_pool", MockPool())

    def req_from(ip: str) -> Request:
        return Request({
            "type": "http", "method": "POST", "path": "/api/tg/email/send-code",
            "headers": [(b"cookie", f"{GATE_COOKIE}={issue_gate_cookie(gate_secret)}".encode())],
            "client": (ip, 12345),
        })

    # Per-email cooldown blocks a second IP immediately.
    first = await send_endpoint(EmailSendCodeBody(email="victim@gmail.com", purpose="login"), req_from("10.0.0.1"))
    assert first["ok"] is True
    second = await send_endpoint(EmailSendCodeBody(email="victim@gmail.com", purpose="login"), req_from("10.0.0.2"))
    assert second.status_code == 429

    # Cross-code 24h failed-attempt cap blocks verify and new send-code even from a fresh IP.
    operations.rate_limits.clear()
    daily_failed = auth.EMAIL_DAILY_FAILED_ATTEMPTS_LIMIT
    blocked_send = await send_endpoint(EmailSendCodeBody(email="victim@gmail.com", purpose="login"), req_from("10.0.0.3"))
    assert blocked_send.status_code == 429
    blocked_verify = await verify_endpoint(
        EmailVerifyCodeBody(email="victim@gmail.com", code="123456", purpose="login"),
        req_from("10.0.0.4"),
    )
    assert blocked_verify.status_code == 429
