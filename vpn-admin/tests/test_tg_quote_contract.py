"""Exercise the actual quote HTTP response, not just tariff resolution."""
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from app.routers.tg import catalog


@pytest.fixture
def quote_app(monkeypatch):
    user = {
        "tg_id": 42,
        "access_type": "premium",
        "subscription_tariff_code": "custom_2_1",
        "subscription_device_limit": 2,
        "subscription_unlimited_devices": False,
        "subscription_expires_at": datetime.utcnow() + timedelta(days=30),
        "blocked_at": None,
    }

    async def authenticated(_request):
        return 42, None

    async def fetch_user(_tg_id):
        return user

    monkeypatch.setattr(catalog, "_require_tg_id", authenticated)
    monkeypatch.setattr(catalog, "_fetch_user", fetch_user)
    app = FastAPI()
    router = APIRouter()
    catalog.register(router)
    app.include_router(router)
    return app, user


@pytest.mark.asyncio
async def test_one_month_renewal_returns_complete_public_quote(quote_app):
    app, _ = quote_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/tg/quote", params={"kind": "add_time", "months": 1})
    assert response.status_code == 200
    result = response.json()
    assert result["code"] == "custom_add_time_2_1"
    assert result["months"] == 1 and result["devices"] == 2
    assert result["stars"] > 0 and result["rubles"] > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,params", [("add_time", {"months": 1}), ("add_devices", {"extra": 1})])
async def test_special_unlimited_device_grant_has_explicit_error_without_downgrade(quote_app, kind, params):
    app, user = quote_app
    user["subscription_unlimited_devices"] = True
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/tg/quote", params={"kind": kind, **params})
    assert response.status_code == 409
    assert response.json() == {"error": "unlimited_devices_plan"}
    assert user["subscription_unlimited_devices"] is True
    assert user["subscription_device_limit"] == 2


@pytest.mark.asyncio
async def test_out_of_range_months_returns_validation_response_not_server_error(quote_app):
    app, _ = quote_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/tg/quote", params={"kind": "add_time", "months": 37})
    assert response.status_code == 422
