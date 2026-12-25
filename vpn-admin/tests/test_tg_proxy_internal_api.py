"""Внутренний API планов прокси (бот→панель): гейт и базовая валидация.

Живая логика выдачи/принуждения планов проверяется на проде точечно
(реального PostgreSQL в юнит-среде нет); здесь — контракт доступа:
без верного X-Internal-Token эндпоинты не должны читать тело и БД.
"""

from fastapi import FastAPI
from fastapi.routing import APIRouter
from fastapi.testclient import TestClient

from app.config import settings
from app.routers.tg_proxies import register


def _client():
    admin = APIRouter(prefix="/admin")
    register(admin)
    app = FastAPI()
    app.include_router(admin)
    return TestClient(app)


def test_internal_proxy_plan_endpoints_require_token():
    original = settings.miniapp_internal_token
    settings.miniapp_internal_token = "unit-test-token"
    try:
        c = _client()
        for call in (
            lambda: c.post("/admin/api/internal/proxy-plans", json={"tg_id": 1}),
            lambda: c.post("/admin/api/internal/proxy-plans",
                           headers={"X-Internal-Token": "nope"}, json={"tg_id": 1}),
            lambda: c.get("/admin/api/internal/proxy-plans/status"),
            lambda: c.get("/admin/api/internal/proxy-plans/status?tg_id=1",
                           headers={"X-Internal-Token": ""}),
            lambda: c.post("/admin/api/internal/user-plans/revoke",
                           headers={"X-Internal-Token": "nope"}, json={"tg_id": 1}),
        ):
            assert call().status_code == 401

        bad_body = c.get("/admin/api/internal/proxy-plans/status?tg_id=x",
                          headers={"X-Internal-Token": "unit-test-token"})
        assert bad_body.status_code == 400
    finally:
        settings.miniapp_internal_token = original


def test_internal_guard_rejects_when_token_not_configured():
    original = settings.miniapp_internal_token
    settings.miniapp_internal_token = ""
    try:
        c = _client()
        resp = c.post("/admin/api/internal/proxy-plans",
                       headers={"X-Internal-Token": ""}, json={"tg_id": 1})
        assert resp.status_code == 401
    finally:
        settings.miniapp_internal_token = original
