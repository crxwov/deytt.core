"""Auth, profile isolation and failure boundaries without external carrier calls."""
import asyncio
import base64
import copy
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app import openflux
from app.routers import subscriptions
from tests.test_app_device_slot import DeviceStore, HEADERS, OWNER, HWID


ROOMS = base64.urlsafe_b64encode(json.dumps(["00000000-0000-0000-0000-000000000001"]).encode()).decode().rstrip("=")


def profile(expiry):
    return {"version": 1, "profiles": [{"id": "openflux:DE", "country": "DE", "label": "германия",
            "expires_at": expiry, "secret": "a" * 43, "context": "deytt-openflux-v1:" + "b" * 48,
            "transports": [{"type": "cupsonline", "name": "cupsonline", "url": ROOMS, "priority": 100}]}]}


class Store(DeviceStore):
    async def fetchrow(self, sql, *args):
        if "FROM tg_users WHERE sub_token" in sql:
            self.queries.append((sql, args))
            if self.user is None:
                return None
            return dict(zip(("tg_id", "access_type", "blocked_at", "subscription_expires_at", "device_limit", "subscription_tariff_code", "unlimited"), self.user))
        if "FROM deytt_app_devices" in sql and "SELECT hwid" in sql:
            self.queries.append((sql, args))
            return self.devices.get(args[1])
        return await super().fetchrow(sql, *args)


@pytest.fixture
def endpoint(monkeypatch):
    store = Store()
    calls = []
    async def controller(config, method, path, body=None, **kwargs):
        calls.append((method, path, body))
        if path == "/lease":
            assert store.device is None or store.device["hwid"] == HWID
            return profile(body["expires_at"])
        return {"ok": True}
    monkeypatch.setenv("OPENFLUX_MANAGER_URL", "https://exit.example/internal/openflux/v1")
    monkeypatch.setenv("OPENFLUX_MANAGER_TOKEN", "t" * 43)
    monkeypatch.setattr(openflux.db, "connect", store.connect)
    monkeypatch.setattr(openflux, "manager_request", controller)
    monkeypatch.setattr(subscriptions, "probe_subscription_token", lambda: "")
    app = FastAPI()
    subscriptions.register(app)
    return TestClient(app), store, calls


URL = "/sub/token/test-subscription?format=openflux"


def test_profile_claimed_only_after_usable_controller_response(endpoint):
    http, store, calls = endpoint
    response = http.get(URL, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["profiles"][0]["id"] == "openflux:DE"
    assert response.headers["cache-control"] == "no-store"
    assert store.device["hwid"] == HWID
    assert [call[1] for call in calls] == ["/lease", "/confirm"]
    payload = calls[0][2]
    assert set(payload) == {"device_id", "owner_id", "session_id", "expires_at"}
    assert all(len(payload[key]) == 64 for key in ("device_id", "owner_id", "session_id"))
    assert HWID not in json.dumps(payload) and HEADERS["X-TG-App-Token"] not in json.dumps(payload)


@pytest.mark.parametrize("case,status", [("bare", 401), ("session", 401), ("foreign", 403), ("expired_session", 401),
                                          ("desktop", 400), ("hwid", 400), ("blocked", 403), ("expired", 403),
                                          ("proxy_only", 403), ("missing", 404), ("device_blocked", 403), ("happ_blocked", 403)])
def test_first_party_entitlement_required_on_each_request(endpoint, case, status):
    http, store, calls = endpoint
    headers = dict(HEADERS)
    user = list(store.user)
    if case == "bare":
        headers = {}
    elif case == "session":
        headers.pop("X-TG-App-Token")
    elif case == "foreign":
        store.session["tg_id"] += 1
    elif case == "expired_session":
        store.session["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    elif case == "desktop":
        headers["X-Device-Os"] = "Windows"
    elif case == "hwid":
        headers.pop("X-HWID")
    elif case == "blocked":
        user[2] = datetime.now(timezone.utc)
    elif case == "expired":
        user[3] = datetime.now(timezone.utc) - timedelta(seconds=1)
    elif case == "proxy_only":
        user[5] = "proxy_only"
    elif case == "device_blocked":
        store.device = {"hwid": HWID, "device_model": "phone", "blocked_at": datetime.now(timezone.utc)}
    elif case == "happ_blocked":
        store.happ_blocked = True
    store.user = None if case == "missing" else tuple(user)
    response = http.get(URL, headers=headers)
    assert response.status_code == status
    assert not any(call[1] == "/lease" for call in calls)
    assert not any("INSERT INTO deytt_app_devices" in sql for sql, _ in store.queries)


def test_controller_failure_never_claims_free_slot(endpoint, monkeypatch):
    http, store, calls = endpoint
    monkeypatch.setattr(openflux, "manager_request", AsyncMock(side_effect=openflux.ManagerUnavailable()))
    response = http.get(URL, headers=HEADERS)
    assert response.status_code == 503 and response.json() == {"error": "openflux_unavailable"}
    assert store.device is None


@pytest.mark.parametrize("damage", ["direct", "empty_rooms", "expired", "extra_transport", "short_key", "remote_url", "object_rooms"])
def test_unusable_or_malicious_profile_is_revoked_without_claim(endpoint, monkeypatch, damage):
    http, store, calls = endpoint
    async def controller(config, method, path, body=None, **kwargs):
        calls.append((method, path, body))
        if path != "/lease":
            return {"ok": True}
        data = profile(body["expires_at"])
        item = data["profiles"][0]
        if damage == "direct": item["transports"][0]["type"] = "direct"
        elif damage == "empty_rooms": item["transports"][0]["url"] = ""
        elif damage == "expired": item["expires_at"] = 1
        elif damage == "extra_transport": item["transports"].append({"type": "direct"})
        elif damage == "short_key": item["secret"] = "short"
        elif damage == "remote_url": item["transports"][0]["url"] = "https://attacker.example/"
        else: item["transports"][0]["url"] = base64.urlsafe_b64encode(json.dumps([{"url":"x"*50}]).encode()).decode().rstrip("=")
        return data
    monkeypatch.setattr(openflux, "manager_request", controller)
    response = http.get(URL, headers=HEADERS)
    assert response.status_code == 503
    assert store.device is None
    assert calls[-1][1] == "/revoke"


def test_session_revoked_during_provisioning_cleans_worker(endpoint, monkeypatch):
    http, store, calls = endpoint
    original = openflux.manager_request
    async def revoke_during_issue(config, method, path, body=None, **kwargs):
        result = await original(config, method, path, body, **kwargs)
        if path == "/lease": store.session = None
        return result
    monkeypatch.setattr(openflux, "manager_request", revoke_during_issue)
    response = http.get(URL, headers=HEADERS)
    assert response.status_code == 401 and store.device is None
    assert calls[-1][1] == "/revoke"


def test_same_model_reinstall_uses_existing_stable_identity(endpoint):
    http, store, calls = endpoint
    assert http.get(URL, headers=HEADERS).status_code == 200
    first = calls[0][2]["device_id"]
    assert http.get(URL, headers={**HEADERS, "X-HWID": "app-device-654321"}).status_code == 200
    assert calls[2][2]["device_id"] == first


def test_different_model_uses_a_separate_device_identity(endpoint):
    http, store, calls = endpoint
    assert http.get(URL, headers=HEADERS).status_code == 200
    first = calls[0][2]["device_id"]

    response = http.get(URL, headers={**HEADERS, "X-HWID": "app-device-654321", "X-Device-Model": "Different Phone"})

    assert response.status_code == 200
    assert calls[2][2]["device_id"] != first
    assert store.device["hwid"] == "app-device-654321"


def test_disabled_or_invalid_configuration_fails_closed(endpoint, monkeypatch):
    http, store, calls = endpoint
    monkeypatch.delenv("OPENFLUX_MANAGER_URL")
    monkeypatch.delenv("OPENFLUX_MANAGER_TOKEN")
    assert http.get(URL, headers=HEADERS).status_code == 503
    monkeypatch.setenv("OPENFLUX_MANAGER_URL", "http://localhost/internal/openflux/v1")
    monkeypatch.setenv("OPENFLUX_MANAGER_TOKEN", "t" * 43)
    assert http.get(URL, headers=HEADERS).status_code == 503
    assert store.device is None and not calls


def test_opaque_id_isolated_by_owner_session_install_and_purpose():
    config = openflux.Config("https://example/internal/openflux/v1", "t" * 43)
    values = {config.opaque("device", 1, "mobile", "a"), config.opaque("device", 2, "mobile", "a"),
              config.opaque("device", 1, "mobile", "b"), config.opaque("owner", 1), config.opaque("session", "1")}
    assert len(values) == 5


def test_reconciliation_revokes_only_invalid_or_shortened_confirmed_leases(monkeypatch):
    config = openflux.Config("https://example/internal/openflux/v1", "t" * 43)
    monkeypatch.setattr(openflux.Config, "load", classmethod(lambda cls: config))
    row = {"tg_id": OWNER, "hwid": HWID, "device_class": "mobile", "session_token_hash": "s"*64,
           "access_type": "premium", "blocked_at": None, "subscription_expires_at": None,
           "subscription_tariff_code": "plus", "session_expires_at": datetime.now(timezone.utc)+timedelta(hours=1)}
    lease = {"device_id": config.opaque("device", OWNER, "mobile", HWID), "owner_id": config.opaque("owner", OWNER),
             "session_id": config.opaque("session", row["session_token_hash"]), "expires_at": int(openflux.time.time())+1000, "confirmed": True}
    calls=[]
    async def controller(config, method, path, body=None, **kwargs):
        calls.append((path,body))
        return {"leases": [copy.deepcopy(lease)]} if path == "/leases" else {}
    from contextlib import asynccontextmanager
    class Pool:
        @asynccontextmanager
        async def acquire(self): yield self
        async def fetch(self, sql): return [row]
    monkeypatch.setattr(openflux.db, "_pool", Pool())
    monkeypatch.setattr(openflux,"manager_request",controller)
    asyncio.run(openflux.reconcile_once())
    assert len(calls)==1
    for change in ("blocked", "session", "expiry", "device"):
        changed = copy.deepcopy(row)
        if change=="blocked": row["blocked_at"]=datetime.now(timezone.utc)
        elif change=="session": row["session_token_hash"]="new-session"
        elif change=="expiry": row["subscription_expires_at"]=datetime.now(timezone.utc)+timedelta(seconds=100)
        else: row["hwid"]="other-device"
        calls.clear()
        asyncio.run(openflux.reconcile_once())
        assert calls[-1] == ("/revoke", {"device_id":lease["device_id"]})
        row.clear(); row.update(changed)
