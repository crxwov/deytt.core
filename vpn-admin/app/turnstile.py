"""Cloudflare Turnstile verification and short-lived site-entry cookies."""

import logging
import hashlib
import hmac
import time

import httpx

GATE_COOKIE = "__Host-deytt-gate"
GATE_TTL = 12 * 60 * 60
SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def issue_gate_cookie(secret: str, now: int | None = None) -> str:
    timestamp = int(time.time()) if now is None else int(now)
    value = str(timestamp)
    signature = hmac.new(
        secret.encode(), f"deytt-site-gate:v1:{value}".encode(), hashlib.sha256
    ).hexdigest()
    return f"{value}.{signature}"


def gate_cookie_is_valid(value: str | None, secret: str, now: int | None = None) -> bool:
    if not value or not secret:
        return False
    try:
        timestamp_text, signature = value.split(".", 1)
        if not timestamp_text.isascii() or not timestamp_text.isdigit():
            return False
        timestamp = int(timestamp_text)
        if timestamp_text != str(timestamp):
            return False
    except (ValueError, TypeError):
        return False
    current_time = int(time.time()) if now is None else int(now)
    if len(signature) != 64 or any(char not in "0123456789abcdef" for char in signature):
        return False
    if timestamp < current_time - GATE_TTL or timestamp > current_time + 30:
        return False
    expected = issue_gate_cookie(secret, timestamp).split(".", 1)[1]
    return hmac.compare_digest(signature, expected)


async def verify_token(token: str, secret: str, hostname: str) -> bool:
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.post(
            SITEVERIFY_URL,
            data={"secret": secret, "response": token},
        )
    result = response.json()
    if isinstance(result, dict):
        logging.getLogger(__name__).warning(
            "Turnstile validation: success=%s codes=%s action=%s hostname_match=%s expected_allowed=%s",
            result.get("success"), result.get("error-codes"), result.get("action"),
            result.get("hostname") == hostname,
            hostname == "deytt.space" or hostname.endswith(".deytt.space"),
        )
    expected_hostname = hostname.lower().rstrip(".")
    verified_hostname = result.get("hostname") if isinstance(result, dict) else None
    return (
        response.is_success
        and isinstance(result, dict)
        and result.get("success") is True
        and result.get("action") == "site_entry"
        and (expected_hostname == "deytt.space" or expected_hostname.endswith(".deytt.space"))
        and isinstance(verified_hostname, str)
        and verified_hostname.lower() == expected_hostname
    )
