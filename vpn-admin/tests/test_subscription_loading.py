"""Native import does not depend on third-party deep-link generation."""
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter, Request

from app.routers.tg import keys, mobile_pair


def endpoint(module, path):
    router = APIRouter()
    module.register(router)
    return next(route.endpoint for route in router.routes if route.path == path)


class Connection:
    @asynccontextmanager
    async def acquire(self):
        yield self

    async def fetch(self, *_args):
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize('native', [True, False])
async def test_keys_only_native_client_skips_happ_service(monkeypatch, native):
    monkeypatch.setattr(keys.db, '_pool', Connection())
    monkeypatch.setattr(keys, '_require_tg_id', AsyncMock(return_value=(123, None)))
    monkeypatch.setattr(keys, '_fetch_user', AsyncMock(return_value={'sub_token': 'test-token'}))
    monkeypatch.setattr(keys, '_latest_tariff_name', AsyncMock(return_value='deytt'))
    monkeypatch.setattr(keys, '_subscription_is_active', lambda _user: True)
    monkeypatch.setattr(keys, '_origin', lambda _request: 'https://example.com')
    deep_link = AsyncMock(return_value='happ://add/https://example.com/sub/token/test-token')
    monkeypatch.setattr(keys, '_create_happ_deep_link', deep_link)
    request = Request({'type': 'http', 'headers': [(b'x-deytt-client', b'deytt-connect')] if native else []})
    response = await endpoint(keys, '/api/tg/keys')(request)
    assert response.status_code == 200
    payload = json.loads(response.body)
    assert payload['happ']['sub_url'].endswith('/test-token')
    assert payload['happ']['copy_url'] == payload['happ']['sub_url']
    assert deep_link.await_count == (0 if native else 1)


class PairConnection(Connection):
    def __init__(self):
        self.consumed = False
        self.sessions = 0
        self.trial_token = None
        self.in_transaction = False
        self.challenge = 'Abcdefghijklmnopqrstuvwx12345678'
        self.fail_insert = False

    @asynccontextmanager
    async def transaction(self):
        before = self.consumed, self.sessions, self.trial_token
        self.in_transaction = True
        try:
            yield self
        except BaseException:
            self.consumed, self.sessions, self.trial_token = before
            raise
        finally:
            self.in_transaction = False

    async def fetchrow(self, query, *_args):
        assert self.in_transaction
        if 'FROM tg_mobile_pair_challenges' in query:
            return {'tg_id': 123, 'tg_username': 'testuser',
                    'code_hash': mobile_pair.code_digest('test-bot-token', self.challenge, '042731'),
                    'expires_at': datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5),
                    'sent_at': datetime.now(timezone.utc).replace(tzinfo=None), 'consumed_at': datetime.now(timezone.utc).replace(tzinfo=None) if self.consumed else None,
                    'failed_attempts': 0}
        if 'FROM tg_users' in query:
            return {
                'tg_id': 123, 'blocked_at': None, 'sub_token': self.trial_token,
                'access_type': 'trial' if self.trial_token else 'none',
            }
        raise AssertionError(query)

    async def execute(self, query, *args):
        assert self.in_transaction
        if 'INSERT INTO tg_app_sessions' in query:
            if self.fail_insert:
                raise RuntimeError('session insert unavailable')
            self.sessions += 1
        elif 'SET consumed_at' in query:
            self.consumed = True
        elif 'INSERT INTO user_claim_history' in query:
            self.trial_token = args[1]
        elif 'DELETE FROM tg_app_sessions' not in query:
            raise AssertionError(query)


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['profile', 'session', 'serialization', None])
async def test_pair_verify_rolls_back_code_until_session_and_response_ready(monkeypatch, failure):
    connection = PairConnection()
    connection.fail_insert = failure == 'session'
    monkeypatch.setattr(mobile_pair.db, '_pool', connection)
    monkeypatch.setattr(mobile_pair.settings, 'bot_token', 'test-bot-token')
    monkeypatch.setattr(mobile_pair, 'get_client_ip', lambda _request: '127.0.0.1')
    monkeypatch.setattr(mobile_pair, 'check_rate_limit', lambda *_a, **_kw: True)

    async def profile(user, *, conn):
        assert conn is connection and conn.in_transaction
        if failure == 'profile':
            raise RuntimeError('profile unavailable')
        return {'profile': object() if failure == 'serialization' else user}

    monkeypatch.setattr(mobile_pair, '_profile_response', profile)
    verify = endpoint(mobile_pair, '/api/tg/mobile/pair/verify')
    body = mobile_pair.MobilePairVerifyBody(challenge=connection.challenge, code='042731')
    request = Request({'type': 'http', 'headers': []})
    if failure:
        with pytest.raises((RuntimeError, TypeError)):
            await verify(body, request)
        assert not connection.consumed and connection.sessions == 0
        assert connection.trial_token is None
    else:
        response = await verify(body, request)
        assert response.status_code == 200
        payload = json.loads(response.body)
        assert payload['token']
        assert payload['profile']['sub_token'] == connection.trial_token
        assert payload['profile']['access_type'] == 'trial'
        assert connection.consumed and connection.sessions == 1
        assert (await verify(body, request)).status_code == 400
        assert connection.sessions == 1


@pytest.mark.asyncio
async def test_pair_code_unicode_digits_are_rejected_before_ascii_encoding(monkeypatch):
    monkeypatch.setattr(mobile_pair.settings, 'bot_token', 'test-bot-token')
    response = await endpoint(mobile_pair, '/api/tg/mobile/pair/verify')(
        mobile_pair.MobilePairVerifyBody(challenge='Abcdefghijklmnopqrstuvwx12345678', code='０４２７３１'),
        Request({'type': 'http', 'headers': []}),
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_profile_assembly_reuses_pair_transaction_connection(monkeypatch):
    from app.routers.tg import profile

    class ProfileConnection:
        async def fetch(self, query, tg_id):
            assert tg_id == 123
            return [
                {"type": "wireguard", "count": 6},
                {"type": "hysteria", "count": 5},
            ]

        async def fetchval(self, query, tg_id):
            if "client_traffic_counters" in query:
                return 42
            return 2 if "GROUP BY hwid" in query else 1

        async def fetchrow(self, query, tg_id):
            raise AssertionError("tariff name must use the current entitlement")

    class NoNestedPool:
        def acquire(self):
            raise AssertionError("Pairing must never acquire a nested connection")

    monkeypatch.setattr(profile.db, "_pool", NoNestedPool())
    payload = await profile._profile_response(
        {"tg_id": 123, "access_type": "trial", "subscription_tariff_code": "custom_7_30",
         "subscription_device_limit": 7},
        conn=ProfileConnection(),
    )
    assert payload["profile"]["subscription"]["traffic_total_bytes"] == 42
    assert payload["profile"]["subscription"]["tariff_name"] == "deytt./custom"
    assert payload["devices"]["happ_devices"] == 2
    assert payload["profile"]["subscription"]["devices_used"] == 2


@pytest.mark.parametrize("address,expected", [
    ("10.8.0.2/24", "10.8.0.2/24"),
    ("fd00::2", "fd00::2/128"),
])
def test_optional_awg_accepts_cidr_and_ipv6_addresses(address, expected):
    import base64
    from app._protocols.subscriptions.singbox import SingboxSubscriptionMixin
    key = base64.b64encode(bytes(32)).decode()
    config = f"[Interface]\nPrivateKey = {key}\n[Peer]\nPublicKey = {key}\nEndpoint = [2001:db8::1]:51820\n"
    result = SingboxSubscriptionMixin._optional_awg_endpoint(config, address)
    assert result["address"] == [expected]
    assert result["peers"][0]["address"] == "2001:db8::1"


def test_optional_awg_rejects_invalid_client_address():
    import base64
    from app._protocols.subscriptions.singbox import SingboxSubscriptionMixin
    key = base64.b64encode(bytes(32)).decode()
    config = f"[Interface]\nPrivateKey = {key}\n[Peer]\nPublicKey = {key}\nEndpoint = wg.example.com:51820\n"
    with pytest.raises(ValueError):
        SingboxSubscriptionMixin._optional_awg_endpoint(config, "not-an-address")
