"""Platega request/response contracts without creating a real charge."""


from decimal import Decimal

import pytest

from payments import platega


class Response:
    def __init__(self, data, status=200):
        self.data = data
        self.status = status

    async def json(self, content_type=None):
        return self.data


class RequestContext:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *args):
        return False


class Session:
    response = Response({})
    calls = []

    def __init__(self, timeout):
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def post(self, url, **kwargs):
        type(self).calls.append(("post", url, kwargs))
        return RequestContext(type(self).response)

    def get(self, url, **kwargs):
        type(self).calls.append(("get", url, kwargs))
        return RequestContext(type(self).response)


@pytest.fixture(autouse=True)
def configured_client(monkeypatch):
    Session.calls.clear()
    monkeypatch.setattr(platega, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(platega, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(platega.aiohttp, "ClientSession", Session)


@pytest.mark.asyncio
async def test_create_payment_uses_v2_checkout_and_preserves_payload():
    Session.response = Response({
        "transactionId": "tx-1", "url": "https://pay.example/tx-1", "status": "PENDING",
    })
    tariff = {"name": "deytt./pro", "months": 1, "rubles": 149}

    payment = await platega.create_payment(
        tg_id=101, username="buyer", tariff=tariff, tariff_code="pro",
    )

    assert payment.redirect_url == "https://pay.example/tx-1"
    method, url, kwargs = Session.calls[0]
    assert method == "post" and url.endswith("/v2/transaction/process")
    assert kwargs["json"]["paymentDetails"] == {"amount": 149, "currency": "RUB"}
    assert platega.parse_payload(kwargs["json"]["payload"]) == (101, "pro")
    assert kwargs["headers"]["X-MerchantId"] == "merchant"


@pytest.mark.asyncio
async def test_create_payment_rejects_http_error_or_incomplete_response():
    tariff = {"name": "deytt./pro", "months": 1, "rubles": 149}
    Session.response = Response({"error": "bad"}, status=400)
    with pytest.raises(platega.PlategaError, match="HTTP 400"):
        await platega.create_payment(tg_id=1, username="u", tariff=tariff, tariff_code="pro")

    Session.response = Response({"transactionId": "tx-only"})
    with pytest.raises(platega.PlategaError, match="lacks"):
        await platega.create_payment(tg_id=1, username="u", tariff=tariff, tariff_code="pro")

    Session.response = Response({"transactionId": "tx", "url": "http://pay.example/tx"})
    with pytest.raises(platega.PlategaError, match="unsafe redirect"):
        await platega.create_payment(tg_id=1, username="u", tariff=tariff, tariff_code="pro")


@pytest.mark.asyncio
async def test_status_endpoint_returns_provider_status():
    Session.response = Response({
        "id": "tx-1",
        "status": "CONFIRMED",
        "paymentDetails": {"amount": 52.92, "currency": "RUB"},
        "payload": platega.make_payload(101, "custom_1_1"),
    })

    assert await platega.get_payment_status("tx-1") == "CONFIRMED"
    assert Session.calls[0][0] == "get"
    assert Session.calls[0][1].endswith("/transaction/tx-1")


@pytest.mark.asyncio
async def test_transaction_details_preserve_decimal_amount_and_payload():
    raw_payload = platega.make_payload(101, "custom_1_1")
    Session.response = Response({
        "id": "tx-1",
        "status": "CONFIRMED",
        "paymentDetails": {"amount": 52.92, "currency": "RUB"},
        "payload": raw_payload,
        "comission": 3.92,
        "comissionType": 0,
    })

    transaction = await platega.get_transaction("tx-1")

    assert str(transaction.amount) == "52.92"
    assert transaction.currency == "RUB"
    assert transaction.payload == raw_payload
    assert transaction.commission == Decimal("3.92")
    assert transaction.commission_type == 0
    assert platega.matches_payment_amount(transaction, Decimal("49"))


@pytest.mark.parametrize("amount,commission,commission_type,expected,accepted", [
    ("52.92", "3.92", 0, "49", True),
    ("160.92", "11.92", 0, "149", True),
    ("18.0", "1.28", 0, "16", True),
    ("22.0", "1.60", 0, "20", True),
    ("21.0", "1.60", 0, "20", False),
    ("23.0", "1.60", 0, "20", False),
    ("22.0", "1.60", 1, "20", False),
    ("23.0", "1.68", 0, "21", True),
    ("17.0", "1.28", 0, "16", False),
    ("19.0", "1.28", 0, "16", False),
    ("18.0", "1.28", 1, "16", False),
    ("18.0", None, 0, "16", False),
    ("53.0", "3.92", 0, "49", True),
    ("50.0", "3.68", 0, "46", True),
    ("50.0", "3.68", 1, "46", False),
    ("50.0", None, 0, "46", False),
    ("51.0", "3.68", 0, "46", False),
    ("64", "4.72", 0, "59", True),
    ("118", "8.72", 0, "109", True),
    ("194", "14.32", 0, "179", True),
    ("323", "23.92", 0, "299", True),
    ("539", "39.92", 0, "499", True),
    ("755", "55.92", 0, "699", True),
    ("754", "55.92", 0, "699", False),
    ("756", "55.92", 0, "699", False),
    ("755", "55.92", 1, "699", False),
    ("755", None, 0, "699", False),
    ("20.0", "1.44", 0, "18", True),
    ("20.0", "0.80", 0, "10", True),
    ("20.0", "3.00", 0, "25", False),
    ("30.0", "2.16", 0, "27", True),
    ("30.0", "3.00", 0, "35", False),
    ("49", "3.92", 1, "49", True),
    ("49", None, None, "49", True),
    ("48", "1", 0, "49", False),
    ("52.91", "3.92", 0, "49", False),
    ("52.93", "3.92", 0, "49", False),
    ("52.92", "3.92", 1, "49", False),
    ("52.92", "3.92", None, "49", False),
    ("52.92", "NaN", 0, "49", False),
    ("52.92", "Infinity", 0, "49", False),
    ("52.92", "-3.92", 0, "49", False),
    ("52.92", "3.92", False, "49", False),
    ("52.92", "3.92", "0", "49", False),
])
def test_amount_matching_with_authenticated_fee(amount, commission, commission_type, expected, accepted):
    transaction = platega.PlategaTransaction(
        "tx", "CONFIRMED", Decimal(amount), "RUB", "{}",
        Decimal(commission) if commission is not None else None, commission_type,
    )
    assert platega.matches_payment_amount(transaction, Decimal(expected)) is accepted


@pytest.mark.parametrize("commission", ["NaN", "Infinity", "-1", "bad", {}])
@pytest.mark.asyncio
async def test_invalid_commission_cannot_authorize_an_overpayment(commission):
    Session.response = Response({
        "id": "tx-1", "status": "CONFIRMED",
        "paymentDetails": {"amount": 52.92, "currency": "RUB"},
        "payload": platega.make_payload(101, "custom_1_1"),
        "comission": commission, "comissionType": 0,
    })
    transaction = await platega.get_transaction("tx-1")
    assert transaction.commission is None
    assert not platega.matches_payment_amount(transaction, Decimal("49"))


@pytest.mark.asyncio
async def test_transaction_details_reject_incomplete_response():
    Session.response = Response({"id": "tx-1", "status": "CONFIRMED"})

    with pytest.raises(platega.PlategaError, match="incomplete"):
        await platega.get_transaction("tx-1")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (platega.make_payload(101, "pro"), (101, "pro")),
        (None, None), ("{}", None), ("not-json", None),
        (platega.make_payload(0, "pro"), None),
    ],
)
def test_payload_validation(raw, expected):
    assert platega.parse_payload(raw) == expected


def test_payload_details_preserve_legacy_api_and_quote_reference():
    raw = platega.make_payload(101, "pro", "quote-id-1234567890123456")
    assert platega.parse_payload(raw) == (101, "pro")
    assert platega.parse_payload_details(raw) == (101, "pro", "quote-id-1234567890123456")
    assert platega.parse_payload_details(platega.make_payload(101, "pro")) == (101, "pro", None)
    assert platega.parse_payload_details(
        '{"tg_id":101,"tariff_code":"pro","quote_id":"bad id"}'
    ) is None
