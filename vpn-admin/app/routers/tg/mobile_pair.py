"""One-time Connect pairing and Telegram sign-in for the browser."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta, timezone
from math import ceil

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.database import db
from app.routers._shared.operations import check_rate_limit
from app.security import get_client_ip
from app.telegram_webapp import APP_SESSION_TTL, SESSION_HEADER
from app.turnstile import GATE_COOKIE, gate_cookie_is_valid

from .common import BOT_USERNAME, _err, _utcnow
from .bot_api import _bot_api
from .profile import _profile_response
from .session import TELEGRAM_TG_ID_MAX, _create_session, _fetch_login_user, _resolve_session

_USERNAME_RE = re.compile(r"^@?([A-Za-z0-9_]{5,32})$")
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{24,64}$")
_CODE_RE = re.compile(r"^[0-9]{6}$")
_MAX_CODE_ATTEMPTS = 5
_CABINET_USERNAME_RE = re.compile(r"_dc([0-9a-f]{14})[0-9a-f]{14}")
_CODE_CONTEXT = b"deytt-mobile-pair:v1:"
logger = logging.getLogger(__name__)


class MobilePairStartBody(BaseModel):
    username: str | None = Field(default=None, max_length=33)


class MobilePairVerifyBody(BaseModel):
    challenge: str = Field(min_length=24, max_length=64)
    code: str = Field(min_length=6, max_length=6)


def normalize_username(value: str | None) -> str | None:
    if not value:
        return None
    match = _USERNAME_RE.fullmatch(value.strip())
    return match.group(1).lower() if match else None


def challenge_digest(challenge: str) -> str:
    return hashlib.sha256(challenge.encode("ascii")).hexdigest()


def code_digest(bot_token: str, challenge: str, code: str) -> str:
    message = _CODE_CONTEXT + challenge.encode("ascii") + b":" + code.encode("ascii")
    return hmac.new(bot_token.encode("utf-8"), message, hashlib.sha256).hexdigest()


def cabinet_code(bot_token: str, digest: str) -> str:
    # Derive the same code for both channels without storing a recoverable OTP.
    message = b"deytt-mobile-pair:otp:" + digest.encode("ascii")
    signature = hmac.digest(bot_token.encode(), message, "sha256")
    return f"{int.from_bytes(signature, 'big') % 1_000_000:06d}"


def cabinet_code_digest(bot_token: str, digest: str, code: str) -> str:
    return "v2" + code_digest(bot_token, digest, code)[:62]


def cabinet_username(bot_token: str, tg_id: int) -> str:
    # The identifier fits the username field in already installed Connect apps.
    account = f"{tg_id:014x}"
    message = b"deytt-mobile-pair:account:" + account.encode("ascii")
    signature = hmac.digest(bot_token.encode(), message, "sha256").hex()
    return f"_dc{account}{signature[:14]}"


def _cabinet_account(bot_token: str, username: str) -> int | None:
    match = _CABINET_USERNAME_RE.fullmatch(username)
    if match is None:
        return None
    tg_id = int(match[1], 16)
    return tg_id if hmac.compare_digest(username, cabinet_username(bot_token, tg_id)) else None


def register(router: APIRouter) -> None:
    @router.get("/api/tg/mobile/pair/cabinet")
    async def get_cabinet_pairing(request: Request):
        tg_id = await _resolve_session(request.headers.get(SESSION_HEADER, ""))
        if tg_id is None:
            return _err(401, "session_expired")
        if not settings.bot_token:
            return _err(503, "pairing_unavailable")
        async with db._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT challenge_hash, code_hash, expires_at, consumed_at, failed_attempts "
                "FROM tg_mobile_pair_challenges WHERE tg_id=$1 AND code_hash LIKE 'v2%' "
                "ORDER BY created_at DESC LIMIT 1",
                tg_id,
            )
        code = None
        expires_in = 0
        if row and row["consumed_at"] is None and row["failed_attempts"] < _MAX_CODE_ATTEMPTS:
            expires_in = max(0, ceil((row["expires_at"] - _utcnow()).total_seconds()))
            if expires_in:
                code = cabinet_code(settings.bot_token, row["challenge_hash"])
                if not hmac.compare_digest(
                    cabinet_code_digest(settings.bot_token, row["challenge_hash"], code), row["code_hash"]
                ):
                    code = None
                    expires_in = 0
        return JSONResponse({
            "username": cabinet_username(settings.bot_token, tg_id),
            "code": code,
            "expires_in": expires_in,
        }, headers={"Cache-Control": "no-store"})

    @router.post("/api/tg/mobile/pair/start")
    async def start_pairing(body: MobilePairStartBody, request: Request):
        # Native apps cannot complete the browser's cookie-based captcha.
        # Browser fetches retain it; both flows still require the OTP and rate limits.
        if any(header in request.headers for header in ("origin", "sec-fetch-mode", "sec-fetch-site")):
            if not settings.turnstile_secret:
                return _err(503, "turnstile_unavailable")
            if not gate_cookie_is_valid(
                request.cookies.get(GATE_COOKIE), settings.turnstile_secret
            ):
                return _err(403, "turnstile_required")
        if not settings.bot_token:
            return _err(503, "pairing_unavailable")

        username: str | None = None
        if body.username and body.username.strip():
            username = normalize_username(body.username)
            if username is None:
                return _err(422, "invalid_username")

        ip = get_client_ip(request)
        if not check_rate_limit(ip, "tg_mobile_pair_start", limit=15, period=300):
            return _err(429, "rate_limited")

        now = _utcnow()
        challenge = secrets.token_urlsafe(24)
        expires_at = now + timedelta(minutes=5)
        digest = challenge_digest(challenge)
        code: str | None = None
        target_tg_id: int | None = None
        delivery = "start_required"
        async with db._pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM tg_mobile_pair_challenges WHERE created_at < $1",
                now - timedelta(days=1),
            )
            if username is not None:
                recent = await conn.fetchval(
                    "SELECT COUNT(*) FROM tg_mobile_pair_challenges "
                    "WHERE username_hint=$1 AND created_at > $2",
                    username,
                    now - timedelta(minutes=15),
                )
                if int(recent or 0) >= 5:
                    return _err(429, "pairing_rate_limited")
                account_id = _cabinet_account(settings.bot_token, username)
                if account_id is not None:
                    account = await conn.fetchrow(
                        "SELECT tg_id, blocked_at FROM tg_users WHERE tg_id=$1",
                        account_id,
                    )
                else:
                    matches = await conn.fetch(
                        "SELECT tg_id, blocked_at FROM tg_users "
                        "WHERE lower(username)=$1 AND tg_id BETWEEN 1 AND $2 ORDER BY tg_id LIMIT 2",
                        username, TELEGRAM_TG_ID_MAX,
                    )
                    account = matches[0] if len(matches) == 1 else None
                if account and account["blocked_at"] is None:
                    target_tg_id = int(account["tg_id"])
                    code = cabinet_code(settings.bot_token, digest)
                    delivery = "cabinet"
            code_hash = cabinet_code_digest(settings.bot_token, digest, code) if code else None
            username_hint = username or ""
            await conn.execute(
                "INSERT INTO tg_mobile_pair_challenges "
                "(challenge_hash, username_hint, tg_id, tg_username, code_hash, "
                "created_at, expires_at, sent_at) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                digest,
                username_hint,
                target_tg_id,
                username if target_tg_id is not None else None,
                code_hash,
                now,
                expires_at,
                now if target_tg_id is not None else None,
            )

        if target_tg_id is not None and 1 <= target_tg_id <= TELEGRAM_TG_ID_MAX and code is not None:
            try:
                await _bot_api("sendMessage", {
                    "chat_id": target_tg_id,
                    "text": (
                        "Код для входа в ./c: "
                        f"{code}\nОн действует 5 минут. Никому его не пересылай."
                    ),
                    "protect_content": True,
                })
                delivery = "sent"
            except Exception as error:
                logger.info(
                    "Mobile pairing code is available in the cabinet after Telegram delivery failed (%s)",
                    type(error).__name__,
                )

        flow = "app" if username else "web"
        return JSONResponse(
            {
                "challenge": challenge,
                "bot_url": f"https://t.me/{BOT_USERNAME}?start={flow}_{challenge}",
                "expires_in": 300,
                "delivery": delivery,
            },
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/tg/mobile/pair/check")
    async def check_pairing(challenge: str, request: Request):
        if not settings.bot_token:
            return _err(503, "pairing_unavailable")
        if not _CHALLENGE_RE.fullmatch(challenge):
            return _err(400, "invalid_challenge")

        now = _utcnow()
        digest = challenge_digest(challenge)
        async with db._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT tg_id, tg_username, code_hash, expires_at, sent_at, "
                "consumed_at FROM tg_mobile_pair_challenges "
                "WHERE challenge_hash=$1",
                digest,
            )
            if row is None or row["consumed_at"] is not None:
                return JSONResponse({"authenticated": False, "expired": True})
            if row["expires_at"] <= now:
                return JSONResponse({"authenticated": False, "expired": True})
            if row["tg_id"] is None or row["sent_at"] is None or not row["code_hash"]:
                return JSONResponse({"authenticated": False, "expired": False})
            return JSONResponse({
                "authenticated": False,
                "expired": False,
                "code_required": True,
            }, headers={"Cache-Control": "no-store"})

    @router.post("/api/tg/mobile/pair/verify")
    async def verify_pairing(body: MobilePairVerifyBody, request: Request):
        if not settings.bot_token:
            return _err(503, "pairing_unavailable")
        if not _CHALLENGE_RE.fullmatch(body.challenge) or not _CODE_RE.fullmatch(body.code):
            return _err(400, "pair_code_invalid")
        ip = get_client_ip(request)
        if not check_rate_limit(ip, "tg_mobile_pair_verify", limit=20, period=300):
            return _err(429, "rate_limited")

        now = _utcnow()
        digest = challenge_digest(body.challenge)
        tg_id: int | None = None
        async with db._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT tg_id, tg_username, code_hash, expires_at, sent_at, "
                    "consumed_at, failed_attempts FROM tg_mobile_pair_challenges "
                    "WHERE challenge_hash=$1 FOR UPDATE",
                    digest,
                )
                if (
                    row is None
                    or row["sent_at"] is None
                    or row["consumed_at"] is not None
                    or row["expires_at"] <= now
                    or row["tg_id"] is None
                    or not row["code_hash"]
                ):
                    return _err(400, "pair_code_invalid")
                if int(row["failed_attempts"] or 0) >= _MAX_CODE_ATTEMPTS:
                    return _err(429, "pair_code_locked")

                stored = row["code_hash"]
                native = stored.startswith("v2")
                candidate = (
                    cabinet_code_digest(settings.bot_token, digest, body.code)
                    if native else code_digest(settings.bot_token, body.challenge, body.code)
                )
                if not hmac.compare_digest(candidate, stored):
                    await conn.execute(
                        "UPDATE tg_mobile_pair_challenges "
                        "SET failed_attempts=failed_attempts+1 WHERE challenge_hash=$1",
                        digest,
                    )
                    return _err(400, "pair_code_invalid")

                tg_id = int(row["tg_id"])
                user = await _fetch_login_user(tg_id, conn=conn)
                if user is None:
                    return _err(404, "not_registered", bot=f"https://t.me/{BOT_USERNAME}")
                if user["blocked_at"] is not None:
                    return _err(403, "account_blocked")
                payload = await _profile_response(user, conn=conn)
                payload["token"] = await _create_session(
                    tg_id,
                    int(now.replace(tzinfo=timezone.utc).timestamp()),
                    conn=conn,
                    auth_method="connect" if native else "telegram",
                    ttl=APP_SESSION_TTL,
                )
                payload["telegram_premium"] = False
                response = JSONResponse(payload, headers={"Cache-Control": "no-store"})
                await conn.execute(
                    "UPDATE tg_mobile_pair_challenges SET consumed_at=$2 "
                    "WHERE challenge_hash=$1",
                    digest,
                    now,
                )
        return response
