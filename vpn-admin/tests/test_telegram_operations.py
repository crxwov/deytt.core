from unittest.mock import AsyncMock

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app.routers import telegram_operations as panel
from app.routers._shared import tg_proxies


def test_operations_reject_missing_auth_invalid_intervals_and_stale_incidents(monkeypatch):
    monkeypatch.setattr(tg_proxies.settings, "miniapp_internal_token", "internal-test")
    monkeypatch.setattr(panel, "_snapshot", lambda: [{"id": "ru-vless", "state": "ok"}])
    set_interval = AsyncMock(return_value=60)
    monkeypatch.setattr(panel, "set_probe_interval", set_interval)
    app = FastAPI()
    router = APIRouter(prefix="/admin")
    panel.register(router)
    app.include_router(router)
    path = "/admin" + panel.PATH
    with TestClient(app) as client:
        assert client.get(path).status_code == 403
        assert client.post(path + "/interval", json={"seconds": 60}).status_code == 403
        headers = {"X-Internal-Token": "internal-test"}
        assert client.post(path + "/interval", headers=headers, json={"seconds": 1}).status_code == 422
        assert client.post(path + "/incident", headers=headers,
                           json={"target": "ru-vless", "state": "closed"}).status_code == 409
        assert set_interval.await_count == 0
        assert client.post(path + "/interval", headers=headers, json={"seconds": 60}).json() == {"seconds": 60}
