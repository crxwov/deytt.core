"""First-party allowance isolation and authentication, including refresh requests."""
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.routers import subscriptions
from app.routers._shared.app_devices import authorize_app_device, is_app_device_request
from app.telegram_webapp import hash_session_token

OWNER = 123
HWID = "app-device-123456"
DEVICE_MODEL = "SM-S928B"
HEADERS = {
    "X-Deytt-Client": "deytt-connect",
    "X-TG-App-Token": "test-session",
    "X-HWID": HWID,
    "X-Device-Model": DEVICE_MODEL,
    "X-Device-Os": "Android",
}


class DeviceStore:
    """Strict SQL fake: owner lock serializes transactions; Happ writes fail."""
    def __init__(self):
        self.conn = self
        self.session = {"tg_id": OWNER, "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}
        self.devices = {}
        self.happ_devices = {}
        self.queries = []
        self.lock = asyncio.Lock()
        self.in_transaction = False
        self.user = (OWNER, "premium", None, None, 3, "plus", False)
        self.happ_blocked = False
        self.active_clients = True
        self.result = None

    @property
    def device(self):
        return self.devices.get("mobile")

    @device.setter
    def device(self, value):
        self.devices["mobile"] = value

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            self.in_transaction = True
            try:
                yield self
            finally:
                self.in_transaction = False

    @asynccontextmanager
    async def connect(self):
        yield self

    async def fetchval(self, sql, *args):
        self.queries.append((sql, args))
        assert "SELECT EXISTS (SELECT 1 FROM clients" in sql and args == (OWNER,)
        return self.active_clients

    async def fetchrow(self, sql, *args):
        self.queries.append((sql, args))
        if "FROM tg_app_sessions" in sql:
            assert args == (hash_session_token("test-session"),)
            return self.session
        assert self.in_transaction
        if "FROM tg_users" in sql:
            assert "FOR UPDATE" in sql and args == (OWNER,)
            return {"tg_id": OWNER}
        if "FROM happ_devices" in sql:
            row = self.happ_devices.get(args[1])
            if self.happ_blocked or (row and row["blocked_at"] is not None):
                return {"blocked_at": datetime.now(timezone.utc)}
            return {"blocked_at": None} if row else None
        assert "FROM deytt_app_devices" in sql and args[0] == OWNER
        assert "device_class=$2" in sql and args[1] in ("mobile", "desktop")
        await asyncio.sleep(0)  # Exercise interleaved enrollment callers.
        return self.devices.get(args[1])

    async def execute(self, sql, *args):
        self.queries.append((sql, args))
        if "UPDATE tg_app_sessions SET expires_at" in sql:
            if self.session is not None:
                self.session["expires_at"] = args[0]
            return "UPDATE 1"
        if "INSERT INTO deytt_app_devices" in sql:
            assert self.in_transaction and "ON CONFLICT (tg_id, device_class)" in sql
            device = self.devices.get(args[6])
            if device is None:
                self.devices[args[6]] = {"hwid": args[1], "blocked_at": None, "device_model": args[4], "session_token_hash": args[7]}
            else:
                if device["hwid"] != args[1]:
                    device["blocked_at"] = None
                device.update({"hwid": args[1], "device_model": args[4] or device["device_model"], "session_token_hash": args[7]})
            return "INSERT 0 1"
        if "INSERT INTO happ_devices" in sql:
            values = args[0] if len(args) == 1 and isinstance(args[0], tuple) else args
            self.happ_devices.setdefault(values[1], {"blocked_at": None})
            return "INSERT 0 1"
        if "FROM tg_users WHERE sub_token" in sql:
            self.result = self.user
        elif "SELECT blocked_at FROM happ_devices" in sql:
            self.result = (datetime.now(timezone.utc),) if self.happ_blocked else None
        elif "COUNT(*) FROM clients" in sql:
            self.result = (1,)
        elif "SELECT id FROM clients" in sql:
            self.result = [(7,)]
        elif "SELECT username FROM tg_users" in sql:
            self.result = ("testuser",)
        elif "COUNT(*) FROM happ_devices" in sql:
            self.result = (3,)  # Existing external slots are all occupied.
        else:
            raise AssertionError("Unexpected query, including any Happ mutation: " + sql)
        return self

    async def fetchone(self):
        return self.result

    async def fetchall(self):
        return self.result


def request(headers=None):
    return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in (HEADERS if headers is None else headers).items()]})


def authorize(store, headers=None):
    return asyncio.run(authorize_app_device(store, OWNER, request(headers)))


def assert_error(response, status, code):
    assert response.status_code == status
    assert json.loads(response.body) == {"error": code}
    assert response.headers["cache-control"] == "no-store"


def test_app_devices_have_no_count_limit_and_are_mirrored_to_happ():
    store = DeviceStore()
    assert authorize(store) is None
    assert authorize(store) is None
    second_hwid = "app-device-654321"
    assert authorize(store, {**HEADERS, "X-HWID": second_hwid, "X-Device-Model": "Different Phone"}) is None
    assert store.device["hwid"] == second_hwid
    assert set(store.happ_devices) == {HWID, second_hwid}
    locks = [i for i, (sql, _) in enumerate(store.queries) if "FOR UPDATE" in sql]
    assert len(locks) == 3
    assert all("FROM happ_devices" in store.queries[i + 1][0] for i in locks)
    assert all("FROM deytt_app_devices" in store.queries[i + 2][0] for i in locks)


def test_changed_install_id_with_same_phone_model_reuses_the_single_slot():
    store = DeviceStore()
    assert authorize(store) is None

    response = authorize(store, {**HEADERS, "X-HWID": "app-device-654321"})

    assert response is None
    assert store.device["hwid"] == "app-device-654321"
    assert store.device["device_model"] == DEVICE_MODEL


def test_phone_and_computer_have_independent_slots():
    store = DeviceStore()
    desktop = {**HEADERS, "X-Device-Os": "Windows", "X-HWID": "app-device-654321", "X-Device-Model": ""}
    assert authorize(store) is None
    assert authorize(store, desktop) is None
    assert set(store.devices) == {"mobile", "desktop"}
    assert authorize(store, {**HEADERS, "X-HWID": "app-device-789012", "X-Device-Model": "Different Phone"}) is None
    assert authorize(store, {**desktop, "X-HWID": HWID}) is None
    assert store.devices["mobile"]["hwid"] == "app-device-789012"
    assert store.devices["desktop"]["hwid"] == HWID


def test_phone_block_does_not_claim_or_block_computer_slot():
    store = DeviceStore()
    assert authorize(store) is None
    store.device["blocked_at"] = datetime.now(timezone.utc)
    assert_error(authorize(store), 403, "device_blocked")
    assert authorize(store, {**HEADERS, "X-Device-Os": "Windows", "X-HWID": "app-device-654321", "X-Device-Model": ""}) is None
    assert store.device["blocked_at"] is not None


@pytest.mark.parametrize("platform", ["", "unknown", "Android Windows"])
def test_unknown_platform_cannot_claim_either_slot(platform):
    store = DeviceStore()
    assert_error(authorize(store, {**HEADERS, "X-Device-Os": platform}), 400, "device_platform_required")
    assert not store.devices


def test_concurrent_phone_and_computer_enrollment_both_succeed():
    async def enroll():
        store = DeviceStore()
        results = await asyncio.gather(
            authorize_app_device(store, OWNER, request()),
            authorize_app_device(store, OWNER, request({**HEADERS, "X-Device-Os": "Windows", "X-HWID": "app-device-654321", "X-Device-Model": ""})),
        )
        assert results == [None, None]
        assert set(store.devices) == {"mobile", "desktop"}
    asyncio.run(enroll())


def test_changed_install_id_with_missing_model_is_rejected():
    store = DeviceStore()
    assert authorize(store) is None
    headers = {**HEADERS, "X-HWID": "app-device-654321"}
    headers.pop("X-Device-Model")

    assert authorize(store, headers) is None
    assert store.device["hwid"] == "app-device-654321"
    assert store.device["device_model"] == DEVICE_MODEL


def test_changed_install_id_with_unknown_stored_model_is_allowed():
    store = DeviceStore()
    assert authorize(store) is None
    store.device["device_model"] = ""

    assert authorize(store, {**HEADERS, "X-HWID": "app-device-654321"}) is None
    assert store.device["hwid"] == "app-device-654321"


def test_specific_happ_device_block_does_not_block_other_app_devices():
    store = DeviceStore()
    assert authorize(store) is None
    blocked_hwid = "app-device-654321"
    store.happ_devices[blocked_hwid] = {"blocked_at": datetime.now(timezone.utc)}
    assert_error(authorize(store, {**HEADERS, "X-HWID": blocked_hwid}), 403, "device_blocked")
    new_hwid = "app-device-789012"
    assert authorize(store, {**HEADERS, "X-HWID": new_hwid, "X-Device-Model": "Different Phone"}) is None
    assert store.device["hwid"] == new_hwid


@pytest.mark.parametrize("case,status,code", [
    ("missing", 401, "session_expired"), ("oversized", 401, "session_expired"),
    ("unknown", 401, "session_expired"), ("expired", 401, "session_expired"),
    ("foreign", 403, "session_owner_mismatch"), ("hwid", 400, "device_identity_required"),
])
def test_session_and_identity_required_even_for_enrolled_device(case, status, code):
    store = DeviceStore()
    assert authorize(store) is None
    headers = dict(HEADERS)
    if case == "missing":
        headers.pop("X-TG-App-Token")
    elif case == "oversized":
        headers["X-TG-App-Token"] = "x" * 129
    elif case == "unknown":
        store.session = None
    elif case == "expired":
        store.session["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    elif case == "foreign":
        store.session["tg_id"] += 1
    else:
        headers.pop("X-HWID")
    before = len(store.queries)
    assert_error(authorize(store, headers), status, code)
    assert not any("INSERT" in sql for sql, _ in store.queries[before:])


def test_blocked_app_slot_cannot_reactivate():
    store = DeviceStore()
    store.device = {"hwid": HWID, "blocked_at": datetime.now(timezone.utc)}
    response = authorize(store)
    assert_error(response, 403, "device_blocked")
    assert response.headers["x-deytt-device-blocked"] == "1"
    new_hwid = "app-device-654321"
    assert authorize(store, {**HEADERS, "X-HWID": new_hwid, "X-Device-Model": "Different Phone"}) is None
    assert store.device["hwid"] == new_hwid
    assert store.device["blocked_at"] is None


def test_concurrent_different_devices_are_both_recorded():
    async def enroll():
        store = DeviceStore()
        results = await asyncio.gather(
            authorize_app_device(store, OWNER, request()),
            authorize_app_device(
                store,
                OWNER,
                request({**HEADERS, "X-HWID": "app-device-654321", "X-Device-Model": "Different Phone"}),
            ),
        )
        assert results == [None, None]
        assert sum("INSERT INTO deytt_app_devices" in sql for sql, _ in store.queries) == 2
        assert set(store.happ_devices) == {HWID, "app-device-654321"}
    asyncio.run(enroll())


def test_concurrent_install_ids_with_same_model_share_one_allowance():
    async def enroll():
        store = DeviceStore()
        results = await asyncio.gather(
            authorize_app_device(store, OWNER, request()),
            authorize_app_device(store, OWNER, request({**HEADERS, "X-HWID": "app-device-654321"})),
        )
        assert results == [None, None]
        assert sum("INSERT INTO deytt_app_devices" in sql for sql, _ in store.queries) == 2
        assert store.device["hwid"] in {HWID, "app-device-654321"}
        assert set(store.happ_devices) == {HWID, "app-device-654321"}
    asyncio.run(enroll())


@pytest.fixture
def endpoint(monkeypatch):
    store = DeviceStore()
    monkeypatch.setattr(subscriptions.db, "connect", store.connect)
    monkeypatch.setattr(subscriptions, "probe_subscription_token", lambda: "")
    monkeypatch.setattr(subscriptions, "_happ_userinfo_for_clients", AsyncMock(return_value="upload=0; download=0; total=0; expire=0"))
    monkeypatch.setattr(subscriptions.protocols, "generate_singbox_subscription", AsyncMock(return_value={"outbounds": [{"type": "vless", "tag": "test-route"}]}))
    monkeypatch.setattr(subscriptions.protocols, "generate_happ_routing_profile", lambda: "")
    app = FastAPI()
    subscriptions.register(app)
    return TestClient(app), store


def test_endpoint_serves_app_with_all_external_slots_full(endpoint):
    http, store = endpoint
    for _ in range(2):
        response = http.get("/sub/token/test-subscription?format=singbox", headers=HEADERS)
        assert response.status_code == 200
        assert response.json()["outbounds"][0]["tag"] == "test-route"
    same_model = http.get(
        "/sub/token/test-subscription?format=singbox",
        headers={**HEADERS, "X-HWID": "app-device-654321"},
    )
    assert same_model.status_code == 200
    response = http.get(
        "/sub/token/test-subscription?format=singbox",
        headers={**HEADERS, "X-HWID": "app-device-789012", "X-Device-Model": "Different Phone"},
    )
    assert response.status_code == 200
    assert store.device["hwid"] == "app-device-789012"
    assert set(store.happ_devices) == {HWID, "app-device-654321", "app-device-789012"}


@pytest.mark.parametrize("is_owner", [True, False])
def test_endpoint_serves_deytt_connect_with_lte_metadata(endpoint, monkeypatch, is_owner):
    monkeypatch.setattr(subscriptions, "lte_xray_metadata", lambda token: "test-lte-meta")
    subscriptions.protocols.generate_singbox_subscription.return_value = {
        "outbounds": [{"type": "urltest", "tag": "🇪🇺 автоподбор"}],
    }
    http, store = endpoint
    monkeypatch.setenv("DEYTT_LTE_OWNER_TG_ID", str(store.user[0] + int(not is_owner)))
    response = http.get(
        "/sub/token/test-subscription?format=singbox",
        headers={**HEADERS, "User-Agent": "deytt-connect/0.11.79"},
    )
    assert response.status_code == 200
    assert response.headers.get("x-deytt-cdn-lte") == "test-lte-meta"


def test_endpoint_omits_lte_metadata_without_auto_pick(endpoint, monkeypatch):
    monkeypatch.setattr(subscriptions, "lte_xray_metadata", lambda token: "test-lte-meta")
    http, _ = endpoint
    response = http.get("/sub/token/test-subscription?format=singbox", headers=HEADERS)
    assert response.status_code == 200
    assert "x-deytt-cdn-lte" not in response.headers


def test_endpoint_existing_happ_block_cannot_be_bypassed(endpoint):
    http, store = endpoint
    store.happ_blocked = True
    response = http.get("/sub/token/test-subscription?format=singbox", headers=HEADERS)
    assert response.status_code == 403
    assert response.json() == {"error": "device_blocked"}
    assert store.device is None


@pytest.mark.parametrize("case", ["blocked", "expired", "proxy_only", "custom_0_", "unknown_token"])
def test_endpoint_ineligible_subscription_never_claims_slot(endpoint, case):
    http, store = endpoint
    user = list(store.user)
    if case == "blocked":
        user[2] = datetime.now(timezone.utc)
    elif case == "expired":
        user[3] = datetime.now(timezone.utc) - timedelta(days=1)
    elif case in ("proxy_only", "custom_0_"):
        user[5] = case
    store.user = None if case == "unknown_token" else tuple(user)
    response = http.get("/sub/token/test-subscription?format=singbox", headers=HEADERS)
    assert response.status_code == (404 if case == "unknown_token" else 403)
    assert store.device is None


def test_marker_is_explicit():
    assert is_app_device_request(request())
    assert not is_app_device_request(request({"User-Agent": "deytt-connect", "X-HWID": HWID}))


@pytest.mark.parametrize("case,status,code", [
    ("missing", 401, "session_expired"), ("expired", 401, "session_expired"),
    ("foreign", 403, "session_owner_mismatch"), ("hwid", 400, "device_identity_required"),
])
def test_endpoint_requires_owner_session_on_every_refresh(endpoint, case, status, code):
    http, store = endpoint
    url = "/sub/token/test-subscription?format=singbox"
    assert http.get(url, headers=HEADERS).status_code == 200
    headers = dict(HEADERS)
    if case == "missing":
        headers.pop("X-TG-App-Token")
    elif case == "expired":
        store.session["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    elif case == "foreign":
        store.session["tg_id"] += 1
    else:
        headers.pop("X-HWID")
    response = http.get(url, headers=headers)
    assert response.status_code == status
    assert response.json() == {"error": code}
    assert response.headers["cache-control"] == "no-store"
    assert store.device["hwid"] == HWID


def test_endpoint_paid_account_without_awg_clients_can_claim_app_slot(endpoint):
    http, store = endpoint
    store.active_clients = False
    response = http.get("/sub/token/test-subscription?format=singbox", headers=HEADERS)
    assert response.status_code == 200
    assert store.device is not None


def test_generation_failure_does_not_claim_app_slot(endpoint, monkeypatch):
    http, store = endpoint
    monkeypatch.setattr(subscriptions.protocols, "generate_singbox_subscription", AsyncMock(return_value=None))
    url = "/sub/token/test-subscription?format=singbox"
    failed = http.get(url, headers=HEADERS)
    assert failed.status_code == 503
    assert failed.json() == {"error": "subscription_unavailable"}
    assert failed.headers["cache-control"] == "no-store"
    assert failed.headers["retry-after"] == "5"
    assert store.device is None
    assert HWID in store.happ_devices

    monkeypatch.setattr(
        subscriptions.protocols,
        "generate_singbox_subscription",
        AsyncMock(return_value={"outbounds": [{"type": "vless", "tag": "test-route"}]}),
    )
    transferred_install = http.get(
        url,
        headers={**HEADERS, "X-HWID": "app-device-654321"},
    )
    assert transferred_install.status_code == 200
    assert store.device["hwid"] == "app-device-654321"
