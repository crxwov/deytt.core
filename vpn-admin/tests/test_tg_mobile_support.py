from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.tg import register, support


class _Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None


class _Connection:
    def transaction(self):
        return _Transaction()

    async def fetchrow(self, query, *args):
        if query.startswith("SELECT id FROM tickets"):
            return None
        if query.startswith("UPDATE tickets"):
            return None
        return None

    async def fetch(self, query, *args):
        return []


class _Acquire:
    async def __aenter__(self):
        return _Connection()

    async def __aexit__(self, *args):
        return None


class _Pool:
    def acquire(self):
        return _Acquire()


def _client(monkeypatch) -> TestClient:
    monkeypatch.setattr(support.db, "_pool", _Pool())

    async def authenticated(request):
        return 123, None

    monkeypatch.setattr(support, "_require_tg_id", authenticated)
    app = FastAPI()
    register(app)
    return TestClient(app)


def test_mobile_support_exposes_thread_reply_and_close_routes():
    app = FastAPI()
    register(app)

    assert "/api/tg/support" in app.openapi()["paths"]
    assert "/api/tg/support/messages" in app.openapi()["paths"]
    assert "/api/tg/support/close" in app.openapi()["paths"]


def test_mobile_support_cannot_reply_to_another_users_or_closed_ticket(monkeypatch):
    monkeypatch.setattr(support, "check_rate_limit", lambda *args, **kwargs: True)

    async def user(tg_id):
        return {"tg_id": tg_id, "username": "u", "blocked_at": None}

    monkeypatch.setattr(support, "_fetch_user", user)
    response = _client(monkeypatch).post(
        "/api/tg/support/messages",
        json={"ticket_id": 987, "text": "Please help"},
    )

    assert response.status_code == 404
    assert response.json()["error"] == "ticket_not_open"


def test_mobile_support_cannot_close_another_users_or_closed_ticket(monkeypatch):
    response = _client(monkeypatch).post("/api/tg/support/close", json={"ticket_id": 987})

    assert response.status_code == 404
    assert response.json()["error"] == "ticket_not_open"
