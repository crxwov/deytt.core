import json
from uuid import UUID

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.database import db
from app.routers.tg import mobile_diagnostics
from app.routers.tg import register


def _client() -> TestClient:
    app = FastAPI()
    register(app)
    return TestClient(app)


def test_authenticated_mobile_probe_is_streamed_with_a_hard_size_cap(monkeypatch):
    monkeypatch.setattr(mobile_diagnostics, "SAMPLE_BYTES", mobile_diagnostics.CHUNK_BYTES + 7)
    async def authenticated(request):
        return 123, None

    async def user(tg_id):
        return {"tg_id": tg_id, "blocked_at": None}

    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", authenticated)
    monkeypatch.setattr(mobile_diagnostics, "_fetch_user", user)
    monkeypatch.setattr(mobile_diagnostics, "check_rate_limit", lambda *args, **kwargs: True)

    response = _client().get("/api/tg/mobile/probe/download", headers={"X-TG-App-Token": "session"})

    assert response.status_code == 200
    assert len(response.content) == mobile_diagnostics.CHUNK_BYTES + 7
    assert response.headers["content-length"] == str(mobile_diagnostics.CHUNK_BYTES + 7)
    assert response.headers["cache-control"].startswith("no-store")


def test_mobile_probe_rejects_expired_session_before_streaming(monkeypatch):
    async def expired(request):
        return None, JSONResponse({"error": "session_expired"}, status_code=401)

    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", expired)
    response = _client().get("/api/tg/mobile/probe/download")

    assert response.status_code == 401
    assert response.json() == {"error": "session_expired"}


def test_mobile_probe_enforces_a_concurrent_sample_limit(monkeypatch):
    async def authenticated(request):
        return 123, None

    async def user(tg_id):
        return {"tg_id": tg_id, "blocked_at": None}

    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", authenticated)
    monkeypatch.setattr(mobile_diagnostics, "_fetch_user", user)
    monkeypatch.setattr(mobile_diagnostics, "check_rate_limit", lambda *args, **kwargs: True)
    monkeypatch.setattr(mobile_diagnostics, "MAX_CONCURRENT_SAMPLES", 0)

    response = _client().get("/api/tg/mobile/probe/download")

    assert response.status_code == 429
    assert response.json()["error"] == "sample_busy"


def test_app_failure_event_uses_session_identity_and_deduplicates(monkeypatch):
    class Pool:
        def __init__(self):
            self.events = {}
            self.queries = []

        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, query, *args):
            self.queries.append((query, args))
            self.events.setdefault((args[0], args[1]), args)

    async def authenticated(_request):
        return 42001, None

    pool = Pool()
    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", authenticated)
    monkeypatch.setattr(mobile_diagnostics, "check_rate_limit", lambda *args, **kwargs: True)
    monkeypatch.setattr(db, "_pool", pool)
    client = _client()
    payload = {
        "event_id": "0190c1e0-7d14-7a00-8000-000000000001",
        "schema_version": 1,
        "platform": "android",
        "version": "0.11.83",
        "code": "download/dns",
    }

    headers = {"content-type": "application/json"}
    body = json.dumps(payload)
    first = client.post("/api/tg/app-events", content=body, headers=headers)
    second = client.post("/api/tg/app-events", content=body, headers=headers)

    assert first.status_code == second.status_code == 202
    assert len(pool.events) == 1
    query, args = pool.queries[0]
    assert "ON CONFLICT (tg_id, event_id) DO NOTHING" in query
    assert args == (
        42001, UUID(payload["event_id"]), 1, "android", "0.11.83", "download/dns"
    )


def test_app_failure_event_rejects_unapproved_codes_and_oversized_bodies(monkeypatch):
    async def authenticated(_request):
        return 42001, None

    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", authenticated)
    monkeypatch.setattr(mobile_diagnostics, "check_rate_limit", lambda *args, **kwargs: True)
    client = _client()
    payload = {
        "event_id": "0190c1e0-7d14-7a00-8000-000000000002",
        "schema_version": 1,
        "platform": "android",
        "version": "0.11.83",
        "code": "download/https://secret.example/profile",
    }

    rejected = client.post("/api/tg/app-events", json=payload)
    malformed_platform = client.post(
        "/api/tg/app-events", json={**payload, "platform": [], "code": "download/dns"}
    )
    extra_field = client.post(
        "/api/tg/app-events", json={**payload, "message": "must not be stored"}
    )
    oversized = client.post(
        "/api/tg/app-events",
        content=b"{" + b" " * 2049 + b"}",
        headers={"content-type": "application/json"},
    )

    assert rejected.status_code == 422
    assert rejected.json() == {"error": "invalid_event"}
    assert malformed_platform.status_code == extra_field.status_code == 422
    assert oversized.status_code == 413
    assert oversized.json() == {"error": "event_too_large"}


def test_app_failure_event_requires_a_valid_app_session(monkeypatch):
    async def expired(_request):
        return None, JSONResponse({"error": "session_expired"}, status_code=401)

    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", expired)

    response = _client().post("/api/tg/app-events", json={})

    assert response.status_code == 401
    assert response.json() == {"error": "session_expired"}


def test_app_failure_event_rate_limits_authenticated_users(monkeypatch):
    async def authenticated(_request):
        return 42001, None

    monkeypatch.setattr(mobile_diagnostics, "_require_tg_id", authenticated)
    monkeypatch.setattr(mobile_diagnostics, "check_rate_limit", lambda *args, **kwargs: False)

    response = _client().post("/api/tg/app-events", json={})

    assert response.status_code == 429
    assert response.json() == {"error": "event_rate_limited"}
