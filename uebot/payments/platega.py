"""Minimal async client and callback payload helpers for Platega."""

import json
import re
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from config import (
    PLATEGA_BASE_URL,
    PLATEGA_FAILED_URL,
    PLATEGA_MERCHANT_ID,
    PLATEGA_RETURN_URL,
    PLATEGA_SECRET,
)


class PlategaError(RuntimeError):
    """Raised when Platega rejects or returns an invalid response."""


@dataclass(frozen=True)
class PlategaPayment:
    transaction_id: str
    redirect_url: str
    status: str


@dataclass(frozen=True)
class PlategaTransaction:
    transaction_id: str
    status: str
    amount: Decimal
    currency: str
    payload: str
    commission: Decimal | None = None
    commission_type: int | None = None


# Provider type observed on customer-paid SBP fees: gross = tariff + commission.
CUSTOMER_COMMISSION_TYPE = 0
PLATEGA_MIN_RUB_FLOORS = {Decimal("20"), Decimal("25"), Decimal("30")}


def matches_payment_amount(transaction: PlategaTransaction, expected: Decimal) -> bool:
    """Validate only merchant-authenticated amounts, never callback body amounts."""
    if not expected.is_finite() or expected <= 0 or not transaction.amount.is_finite():
        return False
    if transaction.amount == expected:
        return True
    commission = getattr(transaction, "commission", None)
    commission_type = getattr(transaction, "commission_type", None)
    if not (
        type(commission_type) is int
        and commission_type == CUSTOMER_COMMISSION_TYPE
        and isinstance(commission, Decimal)
        and commission.is_finite()
        and commission >= 0
    ):
        return False
    gross = expected + commission
    if transaction.amount == gross:
        return True
    # Acquiring rounds the authenticated tariff-plus-fee total up to a whole ruble.
    if (
        commission > 0
        and transaction.amount == gross.to_integral_value(rounding=ROUND_CEILING)
    ):
        return True
    return transaction.amount in PLATEGA_MIN_RUB_FLOORS and gross <= transaction.amount


def make_payload(tg_id: int, tariff_code: str, quote_id: str | None = None) -> str:
    payload = {"tg_id": tg_id, "tariff_code": tariff_code}
    if quote_id is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,32}", quote_id):
            raise ValueError("invalid checkout quote ID")
        payload["quote_id"] = quote_id
    return json.dumps(payload, separators=(",", ":"))


def parse_payload_details(raw: Any) -> tuple[int, str, str | None] | None:
    if not isinstance(raw, str):
        return None
    try:
        payload = json.loads(raw)
        tg_id = int(payload["tg_id"])
        tariff_code = str(payload["tariff_code"])
    except (TypeError, ValueError, KeyError, json.JSONDecodeError):
        return None
    quote_id = payload.get("quote_id")
    if quote_id is not None and (
        not isinstance(quote_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{16,32}", quote_id)
    ):
        return None
    return (tg_id, tariff_code, quote_id) if tg_id > 0 and tariff_code else None


def parse_payload(raw: Any) -> tuple[int, str] | None:
    """Preserve the original payload contract for existing reversal callers."""
    details = parse_payload_details(raw)
    return details[:2] if details else None


async def create_payment(*, tg_id: int, username: str, tariff: dict, tariff_code: str,
                         payment_method: int | None = None,
                         quote_id: str | None = None) -> PlategaPayment:
    if not PLATEGA_MERCHANT_ID or not PLATEGA_SECRET:
        raise PlategaError("Platega credentials are not configured")

    body = {
        "paymentDetails": {"amount": tariff["rubles"], "currency": "RUB"},
        "description": f"{tariff['name']} — {tariff['months']} мес.",
        "return": PLATEGA_RETURN_URL,
        "failedUrl": PLATEGA_FAILED_URL,
        "payload": make_payload(tg_id, tariff_code, quote_id),
        "orderId": f"tg-{tg_id}-{tariff_code}",
        "metadata": {"userId": str(tg_id), "userName": username or "user"},
    }
    if payment_method is not None:
        body["paymentMethod"] = payment_method
    headers = {
        "X-MerchantId": PLATEGA_MERCHANT_ID,
        "X-Secret": PLATEGA_SECRET,
        "Content-Type": "application/json",
    }
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            async with session.post(
                f"{PLATEGA_BASE_URL}{'/transaction/process' if payment_method is not None else '/v2/transaction/process'}",
                json=body, headers=headers
            ) as response:
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise PlategaError("Platega request failed") from exc

    if response.status >= 400:
        raise PlategaError(f"Platega returned HTTP {response.status}")
    if not isinstance(data, dict):
        raise PlategaError("Platega response is not an object")
    transaction_id = data.get("transactionId")
    redirect_url = data.get("redirect") or data.get("url")
    if not isinstance(transaction_id, str) or not isinstance(redirect_url, str):
        raise PlategaError("Platega response lacks transactionId or redirect")
    parsed_redirect = urlsplit(redirect_url)
    if parsed_redirect.scheme != "https" or not parsed_redirect.netloc:
        raise PlategaError("Platega returned an unsafe redirect URL")
    return PlategaPayment(
        transaction_id=transaction_id,
        redirect_url=redirect_url,
        status=str(data.get("status", "PENDING")),
    )


async def get_payment_status(transaction_id: str) -> str:
    """Returns the current Platega status for an unpaid link."""
    return (await get_transaction(transaction_id)).status


async def get_transaction(transaction_id: str) -> PlategaTransaction:
    """Fetch the merchant-authenticated transaction used to apply a callback."""
    if not PLATEGA_MERCHANT_ID or not PLATEGA_SECRET:
        raise PlategaError("Platega credentials are not configured")
    headers = {
        "X-MerchantId": PLATEGA_MERCHANT_ID,
        "X-Secret": PLATEGA_SECRET,
    }
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            async with session.get(
                f"{PLATEGA_BASE_URL}/transaction/{transaction_id}", headers=headers
            ) as response:
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise PlategaError("Platega status request failed") from exc
    if response.status >= 400:
        raise PlategaError(f"Platega status returned HTTP {response.status}")
    if not isinstance(data, dict):
        raise PlategaError("Platega status response is not an object")
    returned_id = data.get("id")
    status = data.get("status")
    payment_details = data.get("paymentDetails")
    if (
        returned_id != transaction_id
        or not isinstance(status, str)
        or not isinstance(payment_details, dict)
        or not isinstance(payment_details.get("currency"), str)
        or not isinstance(data.get("payload"), str)
    ):
        raise PlategaError("Platega status response is incomplete")
    try:
        amount = Decimal(str(payment_details["amount"]))
    except (InvalidOperation, KeyError, TypeError, ValueError) as exc:
        raise PlategaError("Platega status response has invalid amount") from exc
    if not amount.is_finite() or amount <= 0:
        raise PlategaError("Platega status response has invalid amount")
    raw_commission = data.get("comission")
    try:
        commission = Decimal(str(raw_commission)) if raw_commission is not None else None
    except (InvalidOperation, TypeError, ValueError):
        commission = None
    if commission is not None and (not commission.is_finite() or commission < 0):
        commission = None
    commission_type = data.get("comissionType")
    if type(commission_type) is not int:
        commission_type = None
    return PlategaTransaction(
        transaction_id=returned_id,
        status=status,
        amount=amount,
        currency=payment_details["currency"],
        payload=data["payload"],
        commission=commission,
        commission_type=commission_type,
    )
