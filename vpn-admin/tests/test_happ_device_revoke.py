"""Persistent HWID subscription denial with owner isolation and unchanged secrets."""
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.tg import keys
from app.routers import subscriptions


class Database:
    def __init__(self):
        self.blocked = None
        self.queries = []
        self.result = None
        self.unlimited = False
        self.client_token = False
        self.device_count = 0
        self.in_transaction = False

    def acquire(self):
        return self

    def connect(self):
        return self

    def transaction(self):
        self.in_transaction = True
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        pass

    async def fetchrow(self, sql, *args):
        self.queries.append(sql)
        if "FROM tg_users WHERE tg_id=$1 FOR UPDATE" in sql:
            assert self.in_transaction and args == (1,)
            return {"subscription_device_limit": 3, "subscription_unlimited_devices": self.unlimited,
                    "subscription_tariff_code": "plus", "subscription_expires_at": None,
                    "blocked_at": None}
        assert "WHERE id=$1 AND tg_id=$2" in sql
        if args != (7, 1):
            return None
        if "COALESCE" in sql:
            self.blocked = self.blocked or datetime.now(timezone.utc)
        return {"id": 7, "blocked_at": self.blocked}

    async def fetchval(self, sql, tg_id):
        assert self.in_transaction and tg_id == 1 and "blocked_at IS NULL" in sql
        return self.device_count

    async def execute(self, sql, *query_args):
        if sql.startswith("UPDATE happ_devices SET blocked_at=NULL"):
            assert self.in_transaction and query_args == (7, 1)
            self.blocked = None
            return
        args = query_args[0]
        self.queries.append(sql)
        if "FROM tg_users WHERE sub_token" in sql:
            self.result = None if self.client_token else (1, "premium", None, None, 3, "plus", self.unlimited)
        elif "SELECT id, name, config, type, tg_id FROM clients" in sql:
            self.result = (9, "test", '{"sub_token":"shared-test-token"}', "multi", 1)
        elif "FROM tg_users WHERE tg_id=?" in sql:
            self.result = ("premium", None, None, 3, "plus", self.unlimited, None)
        elif "SELECT blocked_at FROM happ_devices" in sql:
            assert args == (1, "device-hwid-123")
            self.result = (self.blocked,)
        else:
            raise AssertionError("Blocked subscription must stop before generating keys: " + sql)
        return self

    async def fetchone(self):
        return self.result


def client(monkeypatch):
    db = Database()
    monkeypatch.setattr(keys.db, "_pool", db)
    monkeypatch.setattr(subscriptions.db, "connect", db.connect)
    monkeypatch.setattr(keys, "check_rate_limit", lambda *args, **kwargs: True)
    monkeypatch.setattr(subscriptions, "probe_subscription_token", lambda: "")

    async def owner(request):
        return 1, None

    monkeypatch.setattr(keys, "_require_tg_id", owner)
    app = FastAPI()
    keys.register(app)
    subscriptions.register(app)
    return TestClient(app), db


def test_revoke_cannot_touch_another_owners_device(monkeypatch):
    http, db = client(monkeypatch)
    response = http.post("/api/tg/happ/devices/revoke", json={"device_id": 8})
    assert response.status_code == 404
    assert db.blocked is None


def test_revoke_is_idempotent_and_does_not_rotate_shared_key(monkeypatch):
    http, db = client(monkeypatch)
    first = http.post("/api/tg/happ/devices/revoke", json={"device_id": 7})
    second = http.post("/api/tg/happ/devices/revoke", json={"device_id": 7})
    assert first.status_code == 200 and second.json() == first.json()
    assert first.json()["active_tunnel_terminated"] is False
    assert all("sub_token" not in query and "DELETE" not in query for query in db.queries)


def test_blocked_hwid_refresh_returns_unreachable_happ_profile_without_reenrolling(monkeypatch):
    http, db = client(monkeypatch)
    http.post("/api/tg/happ/devices/revoke", json={"device_id": 7})
    for unlimited in (False, True):
        db.unlimited = unlimited
        for fmt in ("text", "hysteria", "singbox"):
            for _ in range(2):
                response = http.get("/sub/token/shared-test-token", params={"format": fmt},
                                    headers={"X-HWID": "device-hwid-123"})
                assert response.status_code == 200
                assert response.headers["x-deytt-device-blocked"] == "1"
                if fmt == "singbox":
                    assert response.json()["inbounds"] == []
                    assert response.json()["outbounds"] == [{"type": "direct", "tag": "direct"}]
                else:
                    assert response.text.startswith("#profile-title: Device disabled\n")
                    assert response.text.count("hy2://") == 1
                    assert "0.0.0.0:1" in response.text
                    assert "device-disabled@" in response.text
                    assert "vless://" not in response.text
                    assert "trojan://" not in response.text
    assert not any("INSERT INTO happ_devices" in query for query in db.queries)


def test_blocked_hwid_cannot_bypass_guard_via_legacy_client_token(monkeypatch):
    http, db = client(monkeypatch)
    http.post("/api/tg/happ/devices/revoke", json={"device_id": 7})
    db.client_token = True
    response = http.get("/sub/token/shared-test-token?format=text",
                        headers={"X-HWID": "device-hwid-123"})
    assert response.status_code == 200
    assert response.headers["x-deytt-device-blocked"] == "1"
    assert response.text.startswith("#profile-title: Device disabled\n")
    assert response.text.count("hy2://") == 1
    assert "0.0.0.0:1" in response.text


def test_restore_is_owner_scoped_idempotent_and_does_not_rotate_keys(monkeypatch):
    http, db = client(monkeypatch)
    http.post("/api/tg/happ/devices/revoke", json={"device_id": 7})
    assert http.post("/api/tg/happ/devices/restore", json={"device_id": 8}).status_code == 404
    assert db.blocked is not None
    first = http.post("/api/tg/happ/devices/restore", json={"device_id": 7})
    assert first.status_code == 200 and first.json()["blocked"] is False
    db.device_count = 3
    assert http.post("/api/tg/happ/devices/restore", json={"device_id": 7}).json() == first.json()
    assert all("sub_token" not in query and "DELETE" not in query for query in db.queries)


def test_restore_honors_slot_limit_and_unlimited_account(monkeypatch):
    http, db = client(monkeypatch)
    http.post("/api/tg/happ/devices/revoke", json={"device_id": 7})
    db.device_count = 3
    response = http.post("/api/tg/happ/devices/restore", json={"device_id": 7})
    assert response.status_code == 409 and response.json()["error"] == "device_limit_reached"
    assert db.blocked is not None
    db.unlimited = True
    assert http.post("/api/tg/happ/devices/restore", json={"device_id": 7}).status_code == 200
    assert db.blocked is None
