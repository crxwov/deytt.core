import pytest

from app.routers.tg import bot_api


@pytest.mark.asyncio
async def test_invoice_link_accepts_telegram_string_result(monkeypatch):
    async def telegram(method, payload):
        assert method == "createInvoiceLink"
        assert payload["payload"] == "subscription:q:quote-id-1234567890123456"
        assert payload["prices"][0]["amount"] == 100
        return "https://t.me/$valid-invoice"

    monkeypatch.setattr(bot_api, "_bot_api", telegram)
    assert await bot_api._create_stars_invoice(
        "plus", {"name": "deytt", "devices": 3, "months": 1, "stars": 100}, "ru",
        quote_id="quote-id-1234567890123456",
    ) == "https://t.me/$valid-invoice"
