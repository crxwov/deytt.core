"""Сессии кабинета: выдача/резолв/удаление token по initData."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import secrets
from typing import Optional

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse

from app.database import db
from app.telegram_webapp import (
    APP_SESSION_TTL,
    SESSION_HEADER,
    hash_session_token,
    new_session_token,
    session_expiry,
)

from .bot_api import _channel_gate_ok
from .common import TELEGRAM_TG_ID_MAX, _err, _iso, _utcnow

GOOGLE_TG_ID_MIN = 1_000_000_000_000_000
GOOGLE_TG_ID_MAX = GOOGLE_TG_ID_MIN + 16**13
GUEST_TG_ID_MIN = 6_000_000_000_000_000
GUEST_TG_ID_MAX = GUEST_TG_ID_MIN + 16**12

# ── Базовые SQL-хелперы (asyncpg, как в uebot/_database) ────────────────────

TG_USER_FIELDS = (
    "tg_id, username, first_name, email, registered_at, lang, ui_theme, access_type, sub_token, blocked_at, trial_used_at, "
    "subscription_expires_at, subscription_tariff_code, subscription_device_limit, "
    "subscription_unlimited_devices, subscription_bonus_devices, "
    "subscription_traffic_limit_bytes, subscription_traffic_used_bytes, "
        "subscription_started_at, last_activity, onboarding_completed_at, "
        "promo_discount_percent, promo_discount_expires_at"
)


async def _fetch_user(tg_id: int, *, conn=None) -> Optional[dict]:
    if conn is None:
        async with db._pool.acquire() as connection:
            return await _fetch_user(tg_id, conn=connection)
    row = await conn.fetchrow(f"SELECT {TG_USER_FIELDS} FROM tg_users WHERE tg_id=$1", tg_id)
    return dict(row) if row else None


async def _fetch_login_user(tg_id: int, *, conn) -> Optional[dict]:
    user = await _fetch_user(tg_id, conn=conn)
    if (
        user is None or user["blocked_at"] is not None
        or tg_id >= GUEST_TG_ID_MIN
        or user.get("access_type") not in (None, "none")
        or user.get("trial_used_at") is not None
    ):
        return user

    if not await _channel_gate_ok(tg_id, conn=conn):
        return user

    # Share the bot's claim history so both entry points grant at most one trial.
    await conn.execute(
        """
        WITH claim AS (
            INSERT INTO user_claim_history (tg_id, trial_claimed_at)
            SELECT tg_id, NOW() FROM tg_users
            WHERE tg_id=$1 AND blocked_at IS NULL
              AND COALESCE(access_type, 'none')='none' AND trial_used_at IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM referrals WHERE invitee_tg_id=$1 AND rewarded_at IS NULL
              )
            ON CONFLICT (tg_id) DO UPDATE SET trial_claimed_at=EXCLUDED.trial_claimed_at
            WHERE user_claim_history.trial_claimed_at IS NULL
            RETURNING tg_id
        )
        UPDATE tg_users AS u
        SET access_type='trial', trial_used_at=NOW() AT TIME ZONE 'UTC',
            subscription_expires_at=(NOW() AT TIME ZONE 'UTC') + INTERVAL '24 hours',
            subscription_device_limit=1, subscription_tariff_code=NULL,
            subscription_unlimited_devices=FALSE,
            sub_token=COALESCE(NULLIF(u.sub_token, ''), $2)
        FROM claim
        WHERE u.tg_id=claim.tg_id AND u.blocked_at IS NULL
          AND COALESCE(u.access_type, 'none')='none' AND u.trial_used_at IS NULL
        """,
        tg_id, secrets.token_urlsafe(32),
    )
    return await _fetch_user(tg_id, conn=conn)


async def _create_session(
    tg_id: int,
    auth_date: int,
    *,
    conn=None,
    auth_method: str = "telegram",
    ttl: Optional[timedelta] = None,
) -> str:
    if conn is None:
        async with db._pool.acquire() as connection:
            return await _create_session(
                tg_id, auth_date, conn=connection, auth_method=auth_method, ttl=ttl
            )
    token = new_session_token()
    now = _utcnow()
    # Session insertion can share the pairing transaction: failures must not
    # consume a one-time code without issuing a usable session.
    await conn.execute("DELETE FROM tg_app_sessions WHERE expires_at < $1", now)
    await conn.execute(
        "INSERT INTO tg_app_sessions "
        "(token_hash, tg_id, auth_date, created_at, expires_at, auth_method) "
        "VALUES ($1, $2, $3, $4, $5, $6)",
        hash_session_token(token), tg_id, auth_date, now, session_expiry(now, ttl=ttl), auth_method,
    )
    return token


async def _resolve_session(token: str) -> Optional[int]:
    if not token or len(token) > 128:
        return None
    thash = hash_session_token(token)
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT s.tg_id, s.expires_at, s.auth_method, u.blocked_at "
            "FROM tg_app_sessions s "
            "LEFT JOIN tg_users u ON u.tg_id = s.tg_id "
            "WHERE s.token_hash=$1",
            thash,
        )
        if not row:
            return None
        row_dict = dict(row)
        if row_dict.get("blocked_at") is not None:
            return None
        tg_id = int(row_dict["tg_id"])
        auth_method = row_dict.get("auth_method")
        is_valid_user = (
            (auth_method == "telegram" and 1 <= tg_id <= TELEGRAM_TG_ID_MAX)
            or (
                auth_method in {"google", "email", "connect"}
                and (
                    (1 <= tg_id <= TELEGRAM_TG_ID_MAX)
                    or (GOOGLE_TG_ID_MIN <= tg_id < GOOGLE_TG_ID_MAX)
                )
            )
            or (auth_method in {"guest_checkout", "connect"} and GUEST_TG_ID_MIN <= tg_id < GUEST_TG_ID_MAX)
        )
        if not is_valid_user:
            return None
        expires_at = row_dict["expires_at"]
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        now_utc = datetime.now(timezone.utc)
        if expires_at <= now_utc:
            return None
        # Sliding renewal for active sessions: extend when less than 90 days remain
        if expires_at - now_utc < timedelta(days=90):
            new_expiry = (now_utc + APP_SESSION_TTL).replace(tzinfo=None)
            await conn.execute(
                "UPDATE tg_app_sessions SET expires_at=$1 WHERE token_hash=$2",
                new_expiry, thash,
            )
        return tg_id


async def _delete_session(token: str) -> None:
    if not token:
        return
    async with db._pool.acquire() as conn:
        target = hash_session_token(token)
        row = await conn.fetchrow("SELECT tg_id FROM tg_app_sessions WHERE token_hash=$1", target)
        if row is None:
            return
        async with conn.transaction():
            await conn.fetchrow("SELECT tg_id FROM tg_users WHERE tg_id=$1 FOR UPDATE", row["tg_id"])
            await conn.execute("DELETE FROM tg_app_sessions WHERE token_hash=$1 AND tg_id=$2", target, row["tg_id"])
            await _release_revoked_app_devices(conn, row["tg_id"], target)
    from app.openflux import revoke_owner
    await revoke_owner(int(row["tg_id"]), target)


async def _release_revoked_app_devices(conn, tg_id: int, token_hash: str) -> None:
    """Release only the owner's revoked installation; explicit blocks survive.

    Legacy devices have no session binding. Release them only when the owner
    has no active sessions left, rather than guessing which device was revoked.
    Caller holds the owner row lock used by subscription enrollment.
    """
    await conn.execute("""
        DELETE FROM deytt_app_devices
        WHERE tg_id=$1 AND blocked_at IS NULL AND (
            session_token_hash=$2 OR (session_token_hash IS NULL AND NOT EXISTS (
                SELECT 1 FROM tg_app_sessions WHERE tg_id=$1 AND expires_at>$3
            ))
        )
    """, tg_id, token_hash, _utcnow())


def _extract_session_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    bearer_token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
    return (
        request.headers.get(SESSION_HEADER, "")
        or request.headers.get("X-Session-Token", "")
        or bearer_token
    )


async def _require_tg_id(request: Request) -> tuple[Optional[int], Optional[JSONResponse]]:
    """Достаёт tg_id из заголовка авторизации; (tg_id, None) либо (None, ответ-ошибка)."""
    token = _extract_session_token(request)
    tg_id = await _resolve_session(token)
    if tg_id is None:
        return None, _err(401, "session_expired")
    return tg_id, None



class RevokeSessionBody(BaseModel):
    session_id: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


def _public_session_id(token_hash: str) -> str:
    # Public identity is deliberately distinct from the stored credential digest.
    return hashlib.sha256(f"session-id:{token_hash}".encode()).hexdigest()


def register(router: APIRouter) -> None:
    @router.get("/api/tg/sessions")
    async def list_sessions(request: Request):
        tg_id, error = await _require_tg_id(request)
        if error:
            return error
        current_hash = hash_session_token(_extract_session_token(request))
        async with db._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT token_hash, created_at, expires_at, "
                "(SELECT device_os FROM deytt_app_devices WHERE tg_id=tg_app_sessions.tg_id "
                "AND session_token_hash=tg_app_sessions.token_hash LIMIT 1) AS device_os, "
                "(SELECT device_model FROM deytt_app_devices WHERE tg_id=tg_app_sessions.tg_id "
                "AND session_token_hash=tg_app_sessions.token_hash LIMIT 1) AS device_model "
                "FROM tg_app_sessions "
                "WHERE tg_id=$1 AND expires_at>$2 ORDER BY created_at DESC",
                tg_id, _utcnow(),
            )
        sessions_out = []
        for row in rows:
            is_current = hmac.compare_digest(row["token_hash"], current_hash)
            dev_os = row.get("device_os")
            dev_model = row.get("device_model")
            is_connect = bool(dev_os or dev_model)
            sessions_out.append({
                "id": _public_session_id(row["token_hash"]),
                "client": "deytt-connect" if is_connect else "telegram",
                "label": "deytt./connect" if is_connect else "Telegram Mini App",
                "device_model": dev_model or "",
                "device_os": dev_os or "",
                "created_at": _iso(row["created_at"]),
                "expires_at": _iso(row["expires_at"]),
                "current": is_current,
            })
        return {"sessions": sessions_out}

    @router.post("/api/tg/sessions/revoke")
    async def revoke_session(body: RevokeSessionBody, request: Request):
        tg_id, error = await _require_tg_id(request)
        if error:
            return error
        async with db._pool.acquire() as conn:
            async with conn.transaction():
                await conn.fetchrow("SELECT tg_id FROM tg_users WHERE tg_id=$1 FOR UPDATE", tg_id)
                rows = await conn.fetch(
                    "SELECT token_hash FROM tg_app_sessions WHERE tg_id=$1 AND expires_at>$2",
                    tg_id, _utcnow(),
                )
                target = next((row["token_hash"] for row in rows if hmac.compare_digest(
                    _public_session_id(row["token_hash"]), body.session_id)), None)
                if target is None:
                    return _err(404, "session_not_found")
                await conn.execute(
                    "DELETE FROM tg_app_sessions WHERE token_hash=$1 AND tg_id=$2",
                    target, tg_id,
                )
                await _release_revoked_app_devices(conn, tg_id, target)
        from app.openflux import revoke_owner
        await revoke_owner(int(tg_id), target)
        return {"ok": True, "session_id": body.session_id}
