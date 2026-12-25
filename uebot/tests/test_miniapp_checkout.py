# -*- coding: utf-8 -*-
"""Внутренний checkout-эндпоинт веб-кабинета: токен, валидация, happy path."""

from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from database import Database
from payments import miniapp_checkout as mc
from payments.platega import PlategaError, PlategaPayment

pytestmark = pytest.mark.asyncio

PATH = "/internal/miniapp/platega-checkout"


def _app() -> web.Application:
    app = web.Application()

    async def handler(request: web.Request) -> web.Response:
        return await mc.handle_miniapp_platega_checkout(request, bot=None)

    app.router.add_post(PATH, handler)
    return app


def _client() -> TestClient:
    return TestClient(TestServer(_app()))


async def test_endpoint_closed_without_shared_secret(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "")
    async with _client() as client:
        resp = await client.post(PATH, json={"tg_id": 1, "code": "plus"},
                                 headers={"X-Miniapp-Token": "anything"})
        assert resp.status == 403


async def test_token_required_and_matched(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")
    async with _client() as client:
        resp = await client.post(PATH, json={"tg_id": 1, "code": "plus"})
        assert resp.status == 403
        resp = await client.post(PATH, json={"tg_id": 1, "code": "plus"},
                                 headers={"X-Miniapp-Token": "wrong"})
        assert resp.status == 403


async def test_rejects_malformed_requests(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")
    headers = {"X-Miniapp-Token": "sekret"}
    async with _client() as client:
        resp = await client.post(PATH, data="not json", headers=headers)
        assert resp.status == 400
        resp = await client.post(PATH, json={"tg_id": "abc", "code": "plus"}, headers=headers)
        assert resp.status == 400
        resp = await client.post(PATH, json={"tg_id": 0, "code": "plus"}, headers=headers)
        assert resp.status == 400
        resp = await client.post(PATH, json={"tg_id": 1, "code": "nope_hack"}, headers=headers)
        assert resp.status == 400


async def test_unknown_tariff_code_rejected_before_payment(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")

    async def unexpected_user_lookup(*args, **kwargs):
        raise AssertionError("Database.get_user не должен вызываться для мусорного кода")

    monkeypatch.setattr(Database, "get_user", staticmethod(unexpected_user_lookup))
    async with _client() as client:
        # custom-код с недопустимым числом устройств не резолвится ценой бота
        resp = await client.post(PATH, json={"tg_id": 5, "code": "custom_99_1"},
                                 headers={"X-Miniapp-Token": "sekret"})
        assert resp.status == 400


async def test_unknown_user_gets_404(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")

    async def no_user(tg_id):
        return None

    monkeypatch.setattr(Database, "get_user", staticmethod(no_user))
    async with _client() as client:
        resp = await client.post(PATH, json={"tg_id": 5, "code": "plus"},
                                 headers={"X-Miniapp-Token": "sekret"})
        assert resp.status == 404
        assert (await resp.json())["error"] == "not_registered"


async def test_success_returns_provider_redirect(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")

    async def fake_user(tg_id):
        return {"tg_id": tg_id, "username": "tester"}

    captured = {}

    async def fake_create_payment(**kwargs):
        captured.update(kwargs)
        return PlategaPayment(
            transaction_id="plg-001",
            redirect_url="https://pay.example/checkout/abc",
            status="PENDING",
        )

    monkeypatch.setattr(Database, "get_user", staticmethod(fake_user))
    quote = AsyncMock(return_value="miniapp-quote-123456789012")
    monkeypatch.setattr(Database, "create_checkout_quote", quote)
    monkeypatch.setattr(mc, "create_payment", fake_create_payment)
    async with _client() as client:
        resp = await client.post(PATH, json={"tg_id": 5, "code": "plus"},
                                 headers={"X-Miniapp-Token": "sekret"})
        assert resp.status == 200
        body = await resp.json()
        assert body == {
            "ok": True,
            "external_id": "plg-001",
            "pay_url": "https://pay.example/checkout/abc",
            "amount": body["amount"],
            "stars": body["stars"],
        }
    # карточка создаётся тем же кодом, что и кнопка pay_cards_ в чате:
    assert captured["tg_id"] == 5
    assert captured["tariff_code"] == "plus"
    assert captured["quote_id"] == "miniapp-quote-123456789012"
    assert captured["tariff"]["rubles"] == 109  # базовая цена plus из каталога
    quote.assert_awaited_once()


async def test_provider_failure_maps_to_502(monkeypatch):
    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")

    async def fake_user(tg_id):
        return {"tg_id": tg_id, "username": "tester"}

    async def boom(**kwargs):
        raise PlategaError("Platega request failed")

    monkeypatch.setattr(Database, "get_user", staticmethod(fake_user))
    monkeypatch.setattr(
        Database, "create_checkout_quote",
        staticmethod(AsyncMock(return_value="miniapp-quote-123456789012")),
    )
    monkeypatch.setattr(mc, "create_payment", boom)
    async with _client() as client:
        resp = await client.post(PATH, json={"tg_id": 5, "code": "plus"},
                                 headers={"X-Miniapp-Token": "sekret"})
        assert resp.status == 502
        assert (await resp.json())["error"] == "checkout_unavailable"


async def test_active_promo_discount_applies_to_miniapp_platega_checkout(monkeypatch):
    from handlers._subscription import pricing

    monkeypatch.setattr(mc, "MINIAPP_INTERNAL_TOKEN", "sekret")

    async def fake_user(tg_id):
        return {"tg_id": tg_id, "username": "tester"}

    async def fake_discount(tg_id):
        return 50

    captured = {}

    async def fake_create_payment(**kwargs):
        captured.update(kwargs)
        return PlategaPayment(
            transaction_id="plg-disc-001",
            redirect_url="https://pay.example/checkout/disc",
            status="PENDING",
        )

    monkeypatch.setattr(Database, "get_user", staticmethod(fake_user))
    quote = AsyncMock(return_value="miniapp-quote-123456789012")
    monkeypatch.setattr(Database, "create_checkout_quote", staticmethod(quote))
    monkeypatch.setattr(pricing, "active_promo_discount_percent", fake_discount)
    monkeypatch.setattr(mc, "create_payment", fake_create_payment)
    async with _client() as client:
        resp = await client.post(
            PATH,
            json={"tg_id": 5, "code": "plus"},
            headers={"X-Miniapp-Token": "sekret"},
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["amount"] == 54
    assert captured["tariff"]["rubles"] == 54
    assert captured["tariff"]["discount_percent"] == 50
    assert captured["quote_id"] == "miniapp-quote-123456789012"

