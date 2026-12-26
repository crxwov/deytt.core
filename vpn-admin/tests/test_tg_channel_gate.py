"""Required-channel gate regression tests for Telegram auth, profile, and keys."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.tg import bot_api, common, keys, profile, session


class _NoPool:
    def acquire(self):
        raise AssertionError("Must reuse provided connection instead of acquiring from pool")


class _FakeConn:
    def __init__(self, cached_member=None):
        self.cached_member = cached_member
        self.queries = []
        self.executed = []

    async def fetchrow(self, query, *args):
        self.queries.append((query, args))
        if "channel_membership_checks" in query:
            if self.cached_member is None:
                return None
            return {"is_member": self.cached_member}
        if "FROM tg_users" in query:
            return {
                "tg_id": args[0],
                "username": "new_user",
                "first_name": "New",
                "email": None,
                "registered_at": None,
                "lang": "ru",
                "ui_theme": "theme3",
                "access_type": "none",
                "sub_token": None,
                "blocked_at": None,
                "trial_used_at": None,
                "subscription_expires_at": None,
                "subscription_tariff_code": None,
                "subscription_device_limit": None,
                "subscription_unlimited_devices": False,
                "subscription_bonus_devices": 0,
                "subscription_traffic_limit_bytes": None,
                "subscription_traffic_used_bytes": 0,
                "subscription_started_at": None,
                "last_activity": None,
                "onboarding_completed_at": None,
                "promo_discount_percent": None,
                "promo_discount_expires_at": None,
            }
        raise AssertionError(f"Unexpected fetchrow query: {query}")

    async def execute(self, query, *args):
        self.executed.append((query, args))


@pytest.mark.asyncio
async def test_channel_gate_enforced_for_high_telegram_ids_and_skips_synthetic(monkeypatch):
    monkeypatch.setattr(bot_api.settings, "required_channel_id", "-1001234567890")
    monkeypatch.setattr(bot_api.db, "_pool", _NoPool())
    api_call = AsyncMock(return_value={"status": "left"})
    monkeypatch.setattr(bot_api, "_bot_api", api_call)

    conn = _FakeConn(cached_member=None)
    assert await bot_api._channel_gate_ok(8_500_000_000, conn=conn) is False
    assert api_call.await_count == 1
    assert any("INSERT INTO channel_membership_checks" in q for q, _ in conn.executed)

    api_call.reset_mock()
    assert await bot_api._channel_gate_ok(session.GOOGLE_TG_ID_MIN, conn=conn) is True
    assert api_call.await_count == 0


@pytest.mark.asyncio
async def test_channel_gate_accepts_owner_status_and_reuses_conn(monkeypatch):
    monkeypatch.setattr(bot_api.settings, "required_channel_id", "-1001234567890")
    monkeypatch.setattr(bot_api.db, "_pool", _NoPool())
    monkeypatch.setattr(bot_api, "_bot_api", AsyncMock(return_value={"status": "owner"}))

    conn = _FakeConn(cached_member=None)
    assert await bot_api._channel_gate_ok(common.TELEGRAM_TG_ID_MAX, conn=conn) is True
    assert any("INSERT INTO channel_membership_checks" in q for q, _ in conn.executed)


@pytest.mark.asyncio
@pytest.mark.parametrize("is_member,expects_trial", [(False, False), (True, True)])
async def test_fetch_login_user_grants_trial_only_after_channel_check(monkeypatch, is_member, expects_trial):
    monkeypatch.setattr(session, "_channel_gate_ok", AsyncMock(return_value=is_member))
    conn = _FakeConn()

    user = await session._fetch_login_user(12345, conn=conn)
    assert user is not None
    granted = any("INSERT INTO user_claim_history" in q for q, _ in conn.executed)
    assert granted is expects_trial


def test_get_keys_requires_channel_membership(monkeypatch):
    monkeypatch.setattr(keys.settings, "required_channel_url", "https://t.me/deytt_test")
    monkeypatch.setattr(keys, "_require_tg_id", AsyncMock(return_value=(123, None)))
    monkeypatch.setattr(keys, "_fetch_user", AsyncMock(return_value={"tg_id": 123, "sub_token": "secret-tok"}))
    monkeypatch.setattr(keys, "_channel_gate_ok", AsyncMock(return_value=False))

    app = FastAPI()
    keys.register(app)
    with TestClient(app) as client:
        response = client.get("/api/tg/keys")

    assert response.status_code == 403
    assert response.json() == {
        "error": "channel_required",
        "channel_url": "https://t.me/deytt_test",
    }


@pytest.mark.asyncio
async def test_profile_response_hides_sub_token_when_channel_required(monkeypatch):
    monkeypatch.setattr(profile.settings, "required_channel_url", "https://t.me/deytt_test")
    monkeypatch.setattr(profile, "_channel_gate_ok", AsyncMock(return_value=False))
    monkeypatch.setattr(profile, "_used_devices", AsyncMock(return_value={"awg": 0, "happ": 0, "total": 0, "happ_devices": 0}))
    monkeypatch.setattr(profile, "_latest_tariff_name", AsyncMock(return_value="deytt./trial"))

    class _TrafficConn:
        async def fetchval(self, *_args):
            return 0

    user = {
        "tg_id": 123,
        "access_type": "trial",
        "sub_token": "secret-tok",
        "blocked_at": None,
        "subscription_expires_at": datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1),
    }
    payload = await profile._profile_response(user, conn=_TrafficConn())
    assert payload["profile"]["sub_token"] is None
    assert payload["profile"]["channel_required"] is True
    assert payload["profile"]["channel_url"] == "https://t.me/deytt_test"
