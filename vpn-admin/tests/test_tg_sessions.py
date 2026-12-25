"""Account session identities must never bypass owner-scoped revocation."""
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.routers.tg import session
from app.telegram_webapp import hash_session_token


class Connection:
    def __init__(self):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        self.rows = [dict(token_hash=hash_session_token("current"), tg_id=1, auth_method="telegram",
                          created_at=now, expires_at=now + timedelta(days=1)),
                     dict(token_hash=hash_session_token("other-owner"), tg_id=2, auth_method="telegram",
                          created_at=now, expires_at=now + timedelta(days=1))]
        self.deleted = []
        self.devices = [dict(tg_id=1, session_token_hash=self.rows[0]["token_hash"], blocked_at=None, device_os="Android"),
                        dict(tg_id=2, session_token_hash=self.rows[1]["token_hash"], blocked_at=None, device_os="Windows")]

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def fetch(self, query, tg_id, now):
        assert "WHERE tg_id=$1" in query
        rows = [dict(row) for row in self.rows if row["tg_id"] == tg_id and row["expires_at"] > now]
        for row in rows:
            row["device_os"] = next((device["device_os"] for device in self.devices if device["tg_id"] == tg_id and device["session_token_hash"] == row["token_hash"]), None)
        return rows

    async def fetchrow(self, query, token_hash):
        if "FOR UPDATE" in query:
            return {"tg_id": token_hash}
        return next((r for r in self.rows if r["token_hash"] == token_hash), None)

    async def execute(self, query, *args):
        if "DELETE FROM deytt_app_devices" in query:
            assert "blocked_at IS NULL" in query
            owner, target, now = args
            active = any(row["tg_id"] == owner and row["expires_at"] > now for row in self.rows)
            self.devices = [device for device in self.devices if not (
                device["tg_id"] == owner and device["blocked_at"] is None and
                (device["session_token_hash"] == target or (device["session_token_hash"] is None and not active)))]
        elif "token_hash=$1 AND tg_id=$2" in query:
            self.deleted.append(args)
            self.rows = [r for r in self.rows if (r["token_hash"], r["tg_id"]) != args]
        elif "UPDATE tg_app_sessions SET expires_at=$1 WHERE token_hash=$2" in query:
            new_expiry, thash = args
            for r in self.rows:
                if r["token_hash"] == thash:
                    r["expires_at"] = new_expiry
        else:
            assert "OR tg_id" not in query


class Pool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        return self

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *_args):
        pass


def client(monkeypatch):
    conn = Connection()
    monkeypatch.setattr(session.db, "_pool", Pool(conn))
    app = FastAPI()
    session.register(app)
    return TestClient(app, headers={"X-TG-App-Token": "current"}), conn


def test_session_listing_exposes_only_owner_without_token_digest(monkeypatch):
    http, conn = client(monkeypatch)
    response = http.get("/api/tg/sessions")
    assert response.status_code == 200
    sessions = response.json()["sessions"]
    assert len(sessions) == 1 and sessions[0]["current"] is True
    assert sessions[0]["label"] == "deytt./connect"
    assert conn.rows[0]["token_hash"] not in response.text


def test_cannot_revoke_another_owner_session_even_with_public_id(monkeypatch):
    http, conn = client(monkeypatch)
    foreign_id = session._public_session_id(conn.rows[1]["token_hash"])
    response = http.post("/api/tg/sessions/revoke", json={"session_id": foreign_id})
    assert response.status_code == 404
    assert not conn.deleted


def test_revocation_enforced_on_next_authenticated_request(monkeypatch):
    http, conn = client(monkeypatch)
    own_id = session._public_session_id(conn.rows[0]["token_hash"])
    assert http.post("/api/tg/sessions/revoke", json={"session_id": own_id}).status_code == 200
    assert http.get("/api/tg/sessions").status_code == 401
    assert len(conn.rows) == 1 and conn.rows[0]["tg_id"] == 2
    assert len(conn.devices) == 1 and conn.devices[0]["tg_id"] == 2


def test_revoking_session_preserves_explicit_device_block(monkeypatch):
    http, conn = client(monkeypatch)
    conn.devices[0]["blocked_at"] = datetime.now(timezone.utc)
    own_id = session._public_session_id(conn.rows[0]["token_hash"])
    assert http.post("/api/tg/sessions/revoke", json={"session_id": own_id}).status_code == 200
    assert len(conn.devices) == 2 and conn.devices[0]["blocked_at"] is not None


def test_revoking_last_session_releases_unmapped_legacy_slot(monkeypatch):
    http, conn = client(monkeypatch)
    conn.devices[0]["session_token_hash"] = None
    own_id = session._public_session_id(conn.rows[0]["token_hash"])
    assert http.post("/api/tg/sessions/revoke", json={"session_id": own_id}).status_code == 200
    assert all(device["tg_id"] != 1 for device in conn.devices)


def test_unrelated_session_revocation_keeps_active_device(monkeypatch):
    http, conn = client(monkeypatch)
    other = dict(conn.rows[0], token_hash=hash_session_token("browser"))
    conn.rows.append(other)
    other_id = session._public_session_id(other["token_hash"])
    assert http.post("/api/tg/sessions/revoke", json={"session_id": other_id}).status_code == 200
    assert len(conn.devices) == 2


@pytest.mark.asyncio
async def test_logout_releases_only_its_unblocked_app_slot(monkeypatch):
    http, conn = client(monkeypatch)
    await session._delete_session("current")
    assert len(conn.devices) == 1 and conn.devices[0]["tg_id"] == 2


@pytest.mark.asyncio
async def test_new_login_preserves_other_active_sessions(monkeypatch):
    conn = Connection()
    monkeypatch.setattr(session.db, "_pool", Pool(conn))
    await session._create_session(1, 0)
    assert len(conn.rows) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("parameter", ["token", "t"])
async def test_query_string_cannot_authenticate_a_session(monkeypatch, parameter):
    _, conn = client(monkeypatch)
    request = Request({
        "type": "http", "method": "GET", "path": "/api/tg/me",
        "query_string": f"{parameter}=current".encode(), "headers": [],
    })

    tg_id, error = await session._require_tg_id(request)

    assert tg_id is None
    assert error.status_code == 401
    assert await session._resolve_session("current") == conn.rows[0]["tg_id"]


@pytest.mark.asyncio
async def test_sliding_expiration_renews_active_session(monkeypatch):
    conn = Connection()
    monkeypatch.setattr(session.db, "_pool", Pool(conn))
    original_expiry = conn.rows[0]["expires_at"]
    tg_id = await session._resolve_session("current")
    assert tg_id == 1
    renewed_expiry = conn.rows[0]["expires_at"]
    assert renewed_expiry > original_expiry
    assert (renewed_expiry - original_expiry).days >= 170
