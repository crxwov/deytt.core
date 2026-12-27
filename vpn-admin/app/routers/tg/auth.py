"""Авторизация по initData и выход из кабинета."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time

import httpx
import jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from jwt import PyJWKClient

from app.config import settings
from app.database import db
from app.email_service import is_valid_email, send_verification_code
from app.logging_config import get_logger
from app.routers._shared.operations import check_rate_limit
from app.security import get_client_ip
from app.telegram_webapp import (
    SESSION_HEADER,
    InvalidInitData,
    redact_init_data,
    verify_init_data,
)
from app.turnstile import (
    GATE_COOKIE,
    GATE_TTL,
    gate_cookie_is_valid,
    issue_gate_cookie,
    verify_token,
)
from pathlib import Path
import sys

_SHARED_PARENT = str(Path(__file__).resolve().parents[4])
if _SHARED_PARENT not in sys.path:
    sys.path.insert(0, _SHARED_PARENT)
from shared.async_tasks import spawn_background_task  # noqa: E402

EMAIL_SEND_COOLDOWN_SEC = 60
EMAIL_SEND_HOURLY_LIMIT = 5
EMAIL_SEND_DAILY_LIMIT = 15
EMAIL_VERIFY_WINDOW_LIMIT = 10
EMAIL_DAILY_FAILED_ATTEMPTS_LIMIT = 20

from .common import BOT_USERNAME, _err
from .profile import _profile_response
from .session import _fetch_login_user, _fetch_user, _resolve_session
from .models import (
    TgAuthBody,
    TgWidgetAuthBody,
    TgWebAuthBody,
    EmailSendCodeBody,
    EmailVerifyCodeBody,
    TurnstileVerifyBody,
)
from .session import GOOGLE_TG_ID_MIN, _create_session, _delete_session

logger = get_logger("tg-miniapp")
_google_jwks = PyJWKClient(
    "https://www.googleapis.com/oauth2/v3/certs",
    timeout=5,
    cache_jwk_set=True,
    lifespan=300,
)


def verify_google_id_token(id_token: str) -> dict:
    signing_key = _google_jwks.get_signing_key_from_jwt(id_token).key
    claims = jwt.decode(
        id_token,
        signing_key,
        algorithms=["RS256"],
        audience=settings.google_client_id,
        issuer=("https://accounts.google.com", "accounts.google.com"),
        options={"require": ["exp", "iat", "aud", "iss", "sub", "email", "email_verified"]},
    )
    email_claim = claims["email"]
    if (
        not isinstance(email_claim, str)
        or not isinstance(claims.get("sub"), str)
        or not claims["sub"].strip()
    ):
        raise ValueError("Invalid Google identity")
    email = email_claim.strip().lower()
    local, separator, domain = email.rpartition("@")
    if not separator or not local or claims["email_verified"] is not True:
        raise ValueError("Google email is not verified")
    if domain != "gmail.com" and not str(claims.get("hd") or "").strip():
        raise ValueError("Google Workspace account required")
    claims["email"] = email
    return claims


def _google_tg_id(subject: str) -> int:
    identity_hash = int(hashlib.sha256(subject.encode("utf-8")).hexdigest()[:13], 16)
    return GOOGLE_TG_ID_MIN + identity_hash


def verify_telegram_widget(data: dict, bot_token: str) -> bool:
    check_hash = data.get("hash")
    if not check_hash or not bot_token:
        return False
    check_items = []
    for k in sorted(data.keys()):
        val = data[k]
        if k != "hash" and val is not None and val != "":
            check_items.append(f"{k}={val}")
    data_check_string = "\n".join(check_items)
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    calc_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc_hash, check_hash):
        return False
    if abs(time.time() - int(data.get("auth_date", 0))) > 86400:
        return False
    return True

def register(router: APIRouter):
    @router.get("/api/tg/turnstile/status")
    async def turnstile_status(r: Request):
        if not settings.turnstile_secret:
            return _err(503, "turnstile_unavailable")
        return JSONResponse({
            "verified": gate_cookie_is_valid(
                r.cookies.get(GATE_COOKIE), settings.turnstile_secret
            )
        }, headers={"Cache-Control": "no-store"})

    @router.post("/api/tg/turnstile/verify")
    async def turnstile_verify(body: TurnstileVerifyBody, r: Request):
        if not settings.turnstile_secret:
            return _err(503, "turnstile_unavailable")
        ip = get_client_ip(r)
        if not check_rate_limit(ip, "turnstile_verify", limit=10, period=60):
            return _err(429, "rate_limited")
        try:
            valid = await verify_token(
                body.response, settings.turnstile_secret, r.url.hostname or ""
            )
        except (httpx.HTTPError, ValueError):
            return _err(503, "turnstile_unavailable")
        if not valid:
            return _err(400, "turnstile_failed")
        response = JSONResponse({"verified": True}, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            GATE_COOKIE,
            issue_gate_cookie(settings.turnstile_secret),
            max_age=GATE_TTL,
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @router.post("/api/tg/auth")
    async def tg_auth(body: TgAuthBody, r: Request):
        if not settings.bot_token:
            return _err(503, "miniapp_unavailable")
        ip = get_client_ip(r)
        if not check_rate_limit(ip, "tg_auth", limit=10, period=60):
            return _err(429, "rate_limited")
        try:
            data = verify_init_data(settings.bot_token, body.init_data)
        except InvalidInitData as error:
            # Отпечаток токена процесса: сравниваем с sha256 из .env, чтобы
            # отличить «кривой initData» от «сервис видит другой BOT_TOKEN».
            token_fp = hashlib.sha256(settings.bot_token.encode("utf-8")).hexdigest()[:12] if settings.bot_token else "-"
            logger.info("[TG] initData rejected from %s: %s (token_fp=%s len=%d)", ip, error, token_fp, len(settings.bot_token))
            if str(error) == "hash mismatch":
                logger.info("[TG] initData raw: %s", redact_init_data(body.init_data))
            return _err(401, "invalid_init_data")

        tg_id = data["tg_id"]
        async with db._pool.acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM tg_users WHERE tg_id=$1", tg_id)
        if not exists:
            # Аккаунт заводится только в боте (/start): там реферальная
            # атрибуция, онбординг и выдача ключей.
            return _err(404, "not_registered", bot=f"https://t.me/{BOT_USERNAME}")
        async with db._pool.acquire() as conn:
            await conn.execute(
                "UPDATE tg_users SET username=$2, first_name=$3, last_activity=NOW() "
                "WHERE tg_id=$1",
                tg_id, data["username"] or "user", data["first_name"] or "user",
            )
            user = await _fetch_login_user(tg_id, conn=conn)
        if user is None:
            return _err(404, "not_registered", bot=f"https://t.me/{BOT_USERNAME}")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")
        token = await _create_session(tg_id, data["auth_date"])
        payload = await _profile_response(user)
        payload["token"] = token
        payload["telegram_premium"] = data["is_premium"]
        return JSONResponse(payload)

    @router.post("/api/tg/widget-auth")
    async def tg_widget_auth(body: TgWidgetAuthBody, r: Request):
        if not settings.turnstile_secret:
            return _err(503, "turnstile_unavailable")
        if not gate_cookie_is_valid(r.cookies.get(GATE_COOKIE), settings.turnstile_secret):
            return _err(403, "turnstile_required")
        if not settings.bot_token:
            return _err(503, "miniapp_unavailable")
        ip = get_client_ip(r)
        if not check_rate_limit(ip, "tg_widget_auth", limit=20, period=60):
            return _err(429, "rate_limited")

        data_dict = body.model_dump()
        if not verify_telegram_widget(data_dict, settings.bot_token):
            return _err(401, "invalid_widget_data")

        tg_id = body.id
        async with db._pool.acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM tg_users WHERE tg_id=$1", tg_id)
            if exists:
                await conn.execute(
                    "UPDATE tg_users SET username=$2, first_name=$3, last_activity=NOW() WHERE tg_id=$1",
                    tg_id, body.username or "user", body.first_name or "user",
                )
            else:
                await conn.execute(
                    "INSERT INTO tg_users (tg_id, username, first_name, registered_at, role, access_type, lang, last_activity) "
                    "VALUES ($1, $2, $3, NOW(), 'user', 'none', 'ru', NOW()) "
                    "ON CONFLICT (tg_id) DO NOTHING",
                    tg_id, body.username or "user", body.first_name or "user",
                )
            user = await _fetch_login_user(tg_id, conn=conn)
            if user is not None and user.get("blocked_at") is None:
                token = await _create_session(tg_id, body.auth_date, conn=conn)
                payload = await _profile_response(user, conn=conn)
                payload["token"] = token
                payload["user_exists"] = bool(exists)
                if body.photo_url:
                    payload["profile"]["avatar"] = body.photo_url
                    payload["photo_url"] = body.photo_url
                return JSONResponse(payload)

        return _err(403, "account_blocked")

    @router.post("/api/tg/web-auth")
    async def tg_web_auth(body: TgWebAuthBody, r: Request):
        if not settings.turnstile_secret:
            return _err(503, "turnstile_unavailable")
        if not gate_cookie_is_valid(r.cookies.get(GATE_COOKIE), settings.turnstile_secret):
            return _err(403, "turnstile_required")
        ip = get_client_ip(r)
        if not check_rate_limit(ip, "tg_web_auth", limit=30, period=60):
            return _err(429, "rate_limited")

        if body.provider != "google":
            return _err(400, "unsupported_provider")
        try:
            claims = await asyncio.to_thread(verify_google_id_token, body.id_token)
        except jwt.PyJWKClientConnectionError:
            logger.warning("[TG] Google signing keys unavailable")
            return _err(503, "google_auth_unavailable")
        except (jwt.InvalidTokenError, jwt.PyJWKClientError, ValueError, TypeError):
            return _err(401, "invalid_google_token")

        email_clean = claims["email"].strip().lower()
        if (body.email or "").strip().lower() != email_clean:
            return _err(400, "email_mismatch")

        display_name = claims.get("name")
        username = (
            display_name.strip()
            if isinstance(display_name, str) and display_name.strip()
            else email_clean.split("@")[0]
        )
        first_name = username

        now_ts = int(time.time())
        async with db._pool.acquire() as conn:
            # Сначала проверяем, привязана ли эта проверенная почта Google к существующему Telegram-аккаунту!
            linked_user = await conn.fetchrow(
                "SELECT tg_id FROM tg_users WHERE lower(email) = $1 AND blocked_at IS NULL",
                email_clean,
            )
            if linked_user is not None:
                # Аккаунт Telegram найден: подвязываем его напрямую
                tg_id = int(linked_user["tg_id"])
                exists = True
                await conn.execute(
                    "UPDATE tg_users SET last_activity=NOW() WHERE tg_id=$1",
                    tg_id,
                )
            else:
                # Обычный веб-пользователь Google
                tg_id = _google_tg_id(claims["sub"])
                exists = await conn.fetchval("SELECT 1 FROM tg_users WHERE tg_id=$1", tg_id)
                if not exists:
                    await conn.execute(
                        "INSERT INTO tg_users (tg_id, username, first_name, email, registered_at, role, access_type, lang, last_activity) "
                        "VALUES ($1, $2, $3, $4, NOW(), 'user', 'none', 'ru', NOW()) "
                        "ON CONFLICT (tg_id) DO NOTHING",
                        tg_id, username, first_name, email_clean,
                    )
                else:
                    await conn.execute(
                        "UPDATE tg_users SET username=$2, first_name=$3, email=$4, last_activity=NOW() WHERE tg_id=$1",
                        tg_id, username, first_name, email_clean,
                    )

            user = await _fetch_login_user(tg_id, conn=conn)
            if user is None or user.get("blocked_at") is not None:
                return _err(403, "account_blocked")

            token = await _create_session(
                tg_id, now_ts, conn=conn, auth_method="google"
            )
            payload = await _profile_response(user, conn=conn)
            payload["token"] = token
            payload["user_exists"] = bool(exists)
            return JSONResponse(payload)

    @router.post("/api/tg/email/send-code")
    async def email_send_code(body: EmailSendCodeBody, r: Request):
        ip = get_client_ip(r)
        if not check_rate_limit(ip, "email_send_code", limit=10, period=60):
            return _err(429, "rate_limited")

        purpose = body.purpose if body.purpose in {"login", "link"} else "login"
        if purpose == "login":
            if not settings.turnstile_secret:
                return _err(503, "turnstile_unavailable")
            if not gate_cookie_is_valid(r.cookies.get(GATE_COOKIE), settings.turnstile_secret):
                return _err(403, "turnstile_required")
        email_clean = body.email.strip().lower()
        if not is_valid_email(email_clean):
            return _err(400, "invalid_email")
        if (
            not check_rate_limit(
                f"email:{email_clean}", "email_send_cooldown",
                limit=1, period=EMAIL_SEND_COOLDOWN_SEC,
            )
            or not check_rate_limit(
                f"email:{email_clean}", "email_send_hour",
                limit=EMAIL_SEND_HOURLY_LIMIT, period=3600,
            )
            or not check_rate_limit(
                f"email:{email_clean}", "email_send_day",
                limit=EMAIL_SEND_DAILY_LIMIT, period=86400,
            )
        ):
            return _err(429, "rate_limited")
        target_tg_id = None

        if purpose == "link":
            session_token = r.headers.get(SESSION_HEADER, "")
            target_tg_id = await _resolve_session(session_token)
            if target_tg_id is None:
                return _err(401, "unauthorized")

        async with db._pool.acquire() as conn:
            daily_failed = await conn.fetchval(
                "SELECT COALESCE(SUM(attempts), 0) FROM email_verification_codes "
                "WHERE lower(email) = $1 AND created_at > NOW() - INTERVAL '24 hours'",
                email_clean,
            )
            if int(daily_failed or 0) >= EMAIL_DAILY_FAILED_ATTEMPTS_LIMIT:
                return _err(429, "too_many_attempts")
            if purpose == "link":
                already_linked = await conn.fetchrow(
                    "SELECT tg_id FROM tg_users WHERE lower(email) = $1 AND tg_id != $2 AND blocked_at IS NULL",
                    email_clean, target_tg_id,
                )
                if already_linked:
                    return _err(409, "email_already_linked")
            elif purpose == "login":
                user_exists = await conn.fetchval(
                    "SELECT 1 FROM tg_users WHERE lower(email) = $1 AND blocked_at IS NULL",
                    email_clean,
                )
                if not user_exists:
                    return {"ok": True, "sent": True}

            # Помечаем устаревшими старые неиспользованные коды
            await conn.execute(
                "UPDATE email_verification_codes SET used_at = NOW() "
                "WHERE lower(email) = $1 AND purpose = $2 AND used_at IS NULL",
                email_clean, purpose,
            )
            code = f"{secrets.randbelow(900000) + 100000}"
            await conn.execute(
                "INSERT INTO email_verification_codes (email, code, tg_id, purpose, created_at, expires_at) "
                "VALUES ($1, $2, $3, $4, NOW(), NOW() + INTERVAL '15 minutes')",
                email_clean, code, target_tg_id, purpose,
            )

        # Отправляем в фоновой задаче с сильной ссылкой, чтобы GC не собрал её до отправки
        spawn_background_task(
            send_verification_code(email_clean, code, purpose=purpose),
            name=f"email-code-{purpose}",
            logger=logger,
        )
        return {"ok": True, "email": email_clean}

    @router.post("/api/tg/email/verify-code")
    async def email_verify_code(body: EmailVerifyCodeBody, r: Request):
        ip = get_client_ip(r)
        if not check_rate_limit(ip, "email_verify_code", limit=15, period=60):
            return _err(429, "rate_limited")

        purpose = body.purpose if body.purpose in {"login", "link"} else "login"
        if purpose == "login":
            if not settings.turnstile_secret:
                return _err(503, "turnstile_unavailable")
            if not gate_cookie_is_valid(r.cookies.get(GATE_COOKIE), settings.turnstile_secret):
                return _err(403, "turnstile_required")
        email_clean = body.email.strip().lower()
        code_clean = body.code.strip()
        if not check_rate_limit(
            f"email:{email_clean}", "email_verify_email",
            limit=EMAIL_VERIFY_WINDOW_LIMIT, period=900,
        ):
            return _err(429, "rate_limited")

        if purpose == "link":
            session_token = r.headers.get(SESSION_HEADER, "")
            target_tg_id = await _resolve_session(session_token)
            if target_tg_id is None:
                return _err(401, "unauthorized")

        async with db._pool.acquire() as conn:
            async with conn.transaction():
                daily_failed = await conn.fetchval(
                    "SELECT COALESCE(SUM(attempts), 0) FROM email_verification_codes "
                    "WHERE lower(email) = $1 AND created_at > NOW() - INTERVAL '24 hours'",
                    email_clean,
                )
                if int(daily_failed or 0) >= EMAIL_DAILY_FAILED_ATTEMPTS_LIMIT:
                    return _err(429, "too_many_attempts")
                row = await conn.fetchrow(
                    "SELECT id, attempts, tg_id FROM email_verification_codes "
                    "WHERE lower(email) = $1 AND purpose = $2 AND used_at IS NULL AND expires_at > NOW() "
                    "ORDER BY id DESC LIMIT 1 FOR UPDATE",
                    email_clean, purpose,
                )
                if not row:
                    return _err(400, "code_expired")

                if purpose == "link" and row["tg_id"] != target_tg_id:
                    return _err(400, "code_expired")

                if row["attempts"] >= 5:
                    await conn.execute("UPDATE email_verification_codes SET used_at = NOW() WHERE id = $1", row["id"])
                    return _err(429, "too_many_attempts")

                check_match = await conn.fetchrow(
                    "SELECT 1 FROM email_verification_codes WHERE id = $1 AND code = $2",
                    row["id"], code_clean,
                )
                if not check_match:
                    await conn.execute("UPDATE email_verification_codes SET attempts = attempts + 1 WHERE id = $1", row["id"])
                    return _err(400, "invalid_code")

                await conn.execute("UPDATE email_verification_codes SET used_at = NOW() WHERE id = $1", row["id"])

                if purpose == "link":
                    await conn.execute("UPDATE tg_users SET email = NULL WHERE lower(email) = $1 AND tg_id != $2", email_clean, target_tg_id)
                    await conn.execute("UPDATE tg_users SET email = $1 WHERE tg_id = $2", email_clean, target_tg_id)
                    user = await _fetch_user(target_tg_id, conn=conn)
                    payload = await _profile_response(user, conn=conn) if user else {}
                    return JSONResponse({"ok": True, "email": email_clean, "profile": payload.get("profile")})

                # purpose == "login"
                user_row = await conn.fetchrow(
                    "SELECT tg_id FROM tg_users WHERE lower(email) = $1 AND blocked_at IS NULL",
                    email_clean,
                )
                if not user_row:
                    tg_id = _google_tg_id(f"email:{email_clean}")
                    username = email_clean.split("@")[0]
                    await conn.execute(
                        "INSERT INTO tg_users (tg_id, username, first_name, email, registered_at, role, access_type, lang, last_activity) "
                        "VALUES ($1, $2, $3, $4, NOW(), 'user', 'none', 'ru', NOW()) "
                        "ON CONFLICT (tg_id) DO UPDATE SET email = EXCLUDED.email, last_activity = NOW()",
                        tg_id, username, username, email_clean,
                    )
                else:
                    tg_id = int(user_row["tg_id"])

                user = await _fetch_login_user(tg_id, conn=conn)
                if user is None or user.get("blocked_at") is not None:
                    return _err(403, "account_blocked")

                token = await _create_session(tg_id, int(time.time()), conn=conn, auth_method="email")
                payload = await _profile_response(user, conn=conn)
                payload["token"] = token
                return JSONResponse(payload)

    @router.post("/api/tg/email/unlink")
    async def email_unlink(r: Request):
        session_token = r.headers.get(SESSION_HEADER, "")
        tg_id = await _resolve_session(session_token)
        if tg_id is None:
            return _err(401, "unauthorized")

        async with db._pool.acquire() as conn:
            await conn.execute("UPDATE tg_users SET email = NULL WHERE tg_id = $1", tg_id)
            user = await _fetch_user(tg_id, conn=conn)
            payload = await _profile_response(user, conn=conn) if user else {}
            return JSONResponse({"ok": True, "profile": payload.get("profile")})

    @router.post("/api/tg/logout")
    async def tg_logout(r: Request):
        await _delete_session(r.headers.get(SESSION_HEADER, ""))
        return {"ok": True}

