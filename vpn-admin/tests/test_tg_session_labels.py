from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.tg import session
from app.telegram_webapp import hash_session_token


class Connection:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.rows = [
            {"token_hash": hash_session_token("current"), "tg_id": 1,
             "created_at": now, "expires_at": now + timedelta(days=1),
             "device_model": None, "device_os": None},
            {"token_hash": hash_session_token("connect"), "tg_id": 1,
             "created_at": now, "expires_at": now + timedelta(days=1),
             "device_model": "A001", "device_os": "Android"},
        ]

    async def fetchrow(self, query, token_hash):
        if "FROM tg_app_sessions s" in query:
            return {"tg_id": 1, "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
                    "blocked_at": None, "auth_method": "telegram"}
        raise AssertionError(query)

    async def fetch(self, query, tg_id, now):
        assert "session_token_hash=tg_app_sessions.token_hash" in query
        return self.rows

    async def execute(self, query, *_args):
        assert "UPDATE tg_app_sessions SET expires_at" in query


class Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return self

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        pass


def test_unbound_login_session_does_not_inherit_another_devices_label(monkeypatch):
    monkeypatch.setattr(session.db, "_pool", Pool(Connection()))
    app = FastAPI()
    session.register(app)

    response = TestClient(app, headers={"X-TG-App-Token": "current"}).get("/api/tg/sessions")

    assert response.status_code == 200
    rows = response.json()["sessions"]
    assert rows[0]["client"] == "telegram"
    assert rows[0]["device_model"] == ""
    assert rows[0]["device_os"] == ""
    assert rows[1]["client"] == "deytt-connect"
    assert rows[1]["device_model"] == "A001"
