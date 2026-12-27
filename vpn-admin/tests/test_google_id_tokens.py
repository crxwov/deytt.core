import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter
from pydantic import ValidationError
from starlette.requests import Request

from app.routers.tg import auth
from app.routers.tg import catalog
from app.routers.tg import session
from app.routers.tg.models import TgWebAuthBody
from app.turnstile import GATE_COOKIE, issue_gate_cookie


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
            "sub": "google-user-123",
            "email": "user@gmail.com",
            "email_verified": True,
            "iat": now,
            "exp": now + 60,
        }
        claims.update(overrides)
        return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test"})

    return issue


def test_google_id_token_accepts_verified_gmail_and_workspace(google_token_factory):
    gmail = auth.verify_google_id_token(google_token_factory())
    workspace = auth.verify_google_id_token(google_token_factory(
        email="user@workspace.example", hd="workspace.example",
    ))

    assert gmail["email"] == "user@gmail.com"
    assert workspace["email"] == "user@workspace.example"


def test_google_id_token_rejects_invalid_signature(google_token_factory):
    attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time.time())
    token = jwt.encode({
        "iss": "https://accounts.google.com",
        "aud": auth.settings.google_client_id,
        "sub": "google-user-123",
        "email": "user@gmail.com",
        "email_verified": True,
        "iat": now,
        "exp": now + 60,
    }, attacker_key, algorithm="RS256", headers={"kid": "test"})

    with pytest.raises(jwt.InvalidTokenError):
        auth.verify_google_id_token(token)


@pytest.mark.parametrize("claims", [
    {"email_verified": False},
    {"email": "user@external.example"},
    {"aud": "another-client"},
    {"iss": "https://attacker.example"},
    {"exp": 1},
])
def test_google_id_token_rejects_unverified_or_untrusted_claims(google_token_factory, claims):
    with pytest.raises((ValueError, jwt.InvalidTokenError)):
        auth.verify_google_id_token(google_token_factory(**claims))


@pytest.mark.asyncio
async def test_web_auth_rejects_email_provider_before_database_access(monkeypatch):
    router = APIRouter()
    auth.register(router)
    endpoint = next(route.endpoint for route in router.routes if route.path == "/api/tg/web-auth")
    monkeypatch.setattr(auth, "check_rate_limit", lambda *_args, **_kwargs: True)
    gate_secret = "test-turnstile-secret"
    monkeypatch.setattr(auth.settings, "turnstile_secret", gate_secret)

    class NoDatabaseAccess:
        def acquire(self):
            raise AssertionError("unverified provider reached the database")

    monkeypatch.setattr(auth.db, "_pool", NoDatabaseAccess())
    request = Request({
        "type": "http", "method": "POST", "path": "/api/tg/web-auth",
        "headers": [(b"cookie", f"{GATE_COOKIE}={issue_gate_cookie(gate_secret)}".encode())],
        "client": ("127.0.0.1", 12345),
    })
    response = await endpoint(
        TgWebAuthBody(provider="email", email="owner@gmail.com", id_token="invalid"),
        request,
    )

    assert response.status_code == 400


def test_web_auth_requires_google_id_token():
    with pytest.raises(ValidationError):
        TgWebAuthBody(provider="email", email="owner@gmail.com")


@pytest.mark.asyncio
@pytest.mark.parametrize(("tg_id", "auth_method", "expected"), [
    (8_000_000_001, "legacy", None),
    (session.GOOGLE_TG_ID_MIN + 1, "google", session.GOOGLE_TG_ID_MIN + 1),
    (session.GOOGLE_TG_ID_MIN + 1, "telegram", None),
    (8_000_000_001, "telegram", 8_000_000_001),
    (8_000_000_001, "google", 8_000_000_001),
    (8_000_000_001, "email", 8_000_000_001),
    (0xFFFFFFFFFF, "telegram", 0xFFFFFFFFFF),
    (0x10000000000, "telegram", None),
    (0, "telegram", None),
    (12345, "legacy", None),
    (12345, "telegram", 12345),
    (session.GUEST_TG_ID_MIN + 1, "guest_checkout", session.GUEST_TG_ID_MIN + 1),
    (session.GUEST_TG_ID_MIN + 1, "google", None),
    (9_000_000_001, "guest_checkout", None),
])
async def test_session_resolution_validates_identity_range_for_auth_method(
    monkeypatch, tg_id, auth_method, expected,
):
    row = {
        "tg_id": tg_id,
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "auth_method": auth_method,
        "blocked_at": None,
    }

    class Connection:
        async def fetchrow(self, *_args):
            return row

        async def execute(self, *_args):
            return None

    class Acquire:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return None

    class Pool:
        def acquire(self):
            return Acquire()

    monkeypatch.setattr(session.db, "_pool", Pool())

    assert await session._resolve_session("test-session-token") == expected


def test_guest_checkout_ids_are_separate_from_google_ids():
    guest_id = catalog._guest_tg_id("guest1@example.com")
    assert guest_id != catalog._guest_tg_id("guest2@example.com")
    assert session.GUEST_TG_ID_MIN <= guest_id < session.GUEST_TG_ID_MAX
    assert guest_id < 9_007_199_254_740_991

    google_id = auth._google_tg_id("google-user-123")
    assert session.GOOGLE_TG_ID_MIN <= google_id < session.GOOGLE_TG_ID_MAX
    assert google_id < session.GUEST_TG_ID_MIN
    assert google_id == auth._google_tg_id("google-user-123")
    assert google_id != auth._google_tg_id("different-google-user")
