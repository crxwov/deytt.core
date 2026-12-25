"""Authenticated key actions delegate ownership and never provision locally."""

from datetime import datetime, timedelta
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.routers.tg import keys

COUNTS = {"ok": True, "generated_awg15": 1, "generated_awg31": 2, "generated_happ": 1, "removed_awg": 0}


@pytest.fixture
def routes(monkeypatch):
    state = SimpleNamespace(
        user={"tg_id": 12, "access_type": "trial", "blocked_at": None,
              "subscription_expires_at": datetime.utcnow() + timedelta(days=1),
              "subscription_tariff_code": None},
        auth_error=None, gate=True, rate=True, calls=[],
    )
    async def auth(request):
        return 12, state.auth_error
    async def fetch(owner):
        assert owner == 12
        return state.user
    async def gate(owner):
        assert owner == 12
        return state.gate
    async def action(owner, action, scope="all"):
        state.calls.append((owner, action, scope))
        return COUNTS
    monkeypatch.setattr(keys, "_require_tg_id", auth)
    monkeypatch.setattr(keys, "_fetch_user", fetch)
    monkeypatch.setattr(keys, "_channel_gate_ok", gate)
    monkeypatch.setattr(keys, "check_rate_limit", lambda *a, **k: state.rate)
    monkeypatch.setattr(keys, "_key_action", action)
    app = FastAPI()
    keys.register(app)
    with TestClient(app) as client:
        yield state, client


@pytest.mark.parametrize("action", ["generate", "reset"])
def test_session_required_before_bridge_call(routes, action):
    state, client = routes
    state.auth_error = keys._err(401, "not_authorized")
    response = client.post("/api/tg/keys/" + action, json={"scope": "all"})
    assert response.status_code == 401 and not state.calls


def test_generate_uses_auth_owner_and_ignores_injected_owner(routes):
    state, client = routes
    response = client.post("/api/tg/keys/generate", json={"tg_id": 9999})
    assert response.status_code == 200 and response.json() == COUNTS
    assert state.calls == [(12, "generate", "all")]


@pytest.mark.parametrize("scope", ["all", "happ", "awg"])
def test_reset_preserves_body_contract_and_owner(routes, scope):
    state, client = routes
    response = client.post("/api/tg/keys/reset", json={"scope": scope, "tg_id": 9999})
    assert response.status_code == 200 and response.json() == COUNTS
    assert state.calls == [(12, "reset", scope)]


def test_default_reset_scope_and_invalid_scope(routes):
    state, client = routes
    assert client.post("/api/tg/keys/reset", json={}).status_code == 200
    assert state.calls == [(12, "reset", "all")]
    state.calls.clear()
    response = client.post("/api/tg/keys/reset", json={"scope": "other"})
    assert response.status_code == 400 and not state.calls


@pytest.mark.parametrize("change,error", [
    ({"blocked_at": datetime.utcnow()}, "blocked"),
    ({"access_type": "none"}, "subscription_required"),
    ({"subscription_expires_at": datetime.utcnow() - timedelta(days=1)}, "subscription_required"),
    ({"subscription_tariff_code": "proxy_only-px20x1"}, "proxy_only"),
    ({"subscription_tariff_code": "custom_0_1-px10x1"}, "proxy_only"),
])
@pytest.mark.parametrize("action", ["generate", "reset"])
def test_refetched_account_guards(routes, action, change, error):
    state, client = routes
    state.user.update(change)
    response = client.post("/api/tg/keys/" + action, json={"scope": "all"})
    assert response.status_code == 403 and response.json()["error"] == error
    assert not state.calls


@pytest.mark.parametrize("action", ["generate", "reset"])
def test_unknown_account_rate_and_channel_guards(routes, action):
    state, client = routes
    path = "/api/tg/keys/" + action
    state.rate = False
    assert client.post(path, json={}).status_code == 429
    state.rate = True
    user = state.user
    state.user = None
    assert client.post(path, json={}).status_code == 404
    state.user = user
    state.gate = False
    assert client.post(path, json={}).status_code == 403
    assert not state.calls


@pytest.fixture
def transport(monkeypatch):
    state = SimpleNamespace(status=200, data=dict(COUNTS), calls=[], failure=None)
    class Response:
        @property
        def status(self):
            return state.status
        async def json(self, **kwargs):
            if state.failure:
                raise state.failure
            return state.data
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
    class Session:
        def __init__(self, **kwargs):
            assert kwargs["timeout"].total == 180
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        def post(self, url, **kwargs):
            state.calls.append((url, kwargs))
            return Response()
    monkeypatch.setattr(keys.aiohttp, "ClientSession", Session)
    monkeypatch.setattr(keys.settings, "miniapp_internal_token", "synthetic-secret")
    monkeypatch.setattr(keys.settings, "uebot_callback_base_url", "http://127.0.0.1:8091/")
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["generate", "reset"])
async def test_internal_transport_uses_config_and_only_authenticated_owner(transport, action):
    result = await keys._key_action(12, action, "happ")
    assert result == COUNTS
    url, kwargs = transport.calls[0]
    assert url == "http://127.0.0.1:8091/internal/miniapp/keys/" + action
    assert kwargs["headers"] == {"X-Miniapp-Token": "synthetic-secret"}
    assert kwargs["json"] == ({"tg_id": 12, "scope": "happ"} if action == "reset" else {"tg_id": 12})


@pytest.mark.asyncio
async def test_unconfigured_bridge_is_closed(transport, monkeypatch):
    monkeypatch.setattr(keys.settings, "miniapp_internal_token", "")
    result = await keys._key_action(12, "generate")
    assert result.status_code == 503 and not transport.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("status,error", [(403, "blocked"), (403, "channel_required"),
    (404, "not_registered"), (429, "keys_busy"), (503, "key_generation_unavailable"),
    (503, "channel_check_unavailable"), (502, "keys_unavailable")])
async def test_known_bridge_failures_preserve_safe_status(transport, status, error):
    transport.status, transport.data = status, {"ok": False, "error": error, "secret": "never-forwarded"}
    result = await keys._key_action(12, "reset")
    assert result.status_code == status
    assert json.loads(result.body) == {"error": error}


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [[], {"ok": True}, {**COUNTS, "generated_happ": True},
    {**COUNTS, "generated_awg31": -1}, {"ok": False, "error": "private-profile-address"}])
async def test_malformed_or_sensitive_upstream_response_fails_closed(transport, data, caplog):
    transport.data = data
    result = await keys._key_action(12, "generate")
    assert result.status_code == 502
    assert json.loads(result.body) == {"error": "keys_unavailable"}
    assert "private-profile-address" not in caplog.text


@pytest.mark.asyncio
async def test_transport_error_is_generic(transport, caplog):
    transport.failure = RuntimeError("secret-token-private-config")
    result = await keys._key_action(12, "generate")
    assert result.status_code == 502
    assert "secret-token" not in caplog.text


@pytest.mark.asyncio
async def test_success_never_forwards_profile_or_token(transport):
    transport.data.update(sub_token="private-token", sub_url="https://private.example", config="private-config")
    assert await keys._key_action(12, "generate") == COUNTS
