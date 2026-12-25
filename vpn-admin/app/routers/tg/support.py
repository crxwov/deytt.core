"""Поддержка: тикеты из веб-кабинета (POST /api/tg/support)."""

from __future__ import annotations

import html
import json
import re

from fastapi import APIRouter, Query, Request

from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.routers._shared.operations import check_rate_limit

from .bot_api import _bot_api, _channel_gate_ok
from .common import MIN_TICKET_LENGTH, _err, _iso
from .models import SupportBody, SupportCloseBody, SupportMessageBody
from .session import _require_tg_id, _fetch_user

logger = get_logger("tg-miniapp")


async def _require_registered_user(tg_id: int):
    user = await _fetch_user(tg_id)
    if user is None:
        return None, _err(404, "not_registered")
    if user.get("blocked_at") is not None:
        return None, _err(403, "blocked")
    return user, None

def register(router: APIRouter):
    @router.get("/api/tg/support/tickets")
    async def tg_support_tickets(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        _, error = await _require_registered_user(tg_id)
        if error:
            return error
        async with db._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, status, message_text, created_at FROM tickets "
                "WHERE tg_id=$1 ORDER BY created_at DESC, id DESC LIMIT 50",
                tg_id,
            )
        return {"tickets": [
            {
                "id": int(row["id"]),
                "status": str(row["status"]),
                "created_at": _iso(row["created_at"]),
                "preview": str(row["message_text"] or "")[:80],
            }
            for row in rows
        ]}

    @router.get("/api/tg/support")
    async def tg_support_thread(r: Request, ticket_id: int | None = Query(default=None, ge=1)):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        _, error = await _require_registered_user(tg_id)
        if error:
            return error
        async with db._pool.acquire() as conn:
            if ticket_id is None:
                ticket = await conn.fetchrow(
                    "SELECT id, status, message_text, created_at FROM tickets "
                    "WHERE tg_id=$1 ORDER BY created_at DESC, id DESC LIMIT 1",
                    tg_id,
                )
            else:
                ticket = await conn.fetchrow(
                    "SELECT id, status, message_text, created_at FROM tickets "
                    "WHERE id=$1 AND tg_id=$2 LIMIT 1",
                    ticket_id,
                    tg_id,
                )
            if ticket is None:
                if ticket_id is not None:
                    return _err(404, "ticket_not_found")
                return {"ticket": None, "messages": []}
            rows = await conn.fetch(
                "SELECT id, sender, message_text, created_at "
                "FROM support_ticket_messages WHERE ticket_id=$1 AND tg_id=$2 "
                "AND (sender <> 'support' OR delivery_status='delivered') ORDER BY id",
                int(ticket["id"]),
                tg_id,
            )
        messages = [
            {
                "id": int(row["id"]),
                "sender": str(row["sender"]),
                "text": str(row["message_text"]),
                "created_at": _iso(row["created_at"]),
            }
            for row in rows
        ]
        if ticket["message_text"] and not any(message["sender"] == "user" for message in messages):
            messages.append({
                "id": 0,
                "sender": "user",
                "text": str(ticket["message_text"]),
                "created_at": _iso(ticket["created_at"]),
            })
        messages.sort(key=lambda message: message["id"])
        return {
            "ticket": {"id": int(ticket["id"]), "status": str(ticket["status"])},
            "messages": messages,
        }

    @router.post("/api/tg/support")
    async def tg_support(body: SupportBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "support", limit=4, period=600):
            return _err(429, "rate_limited")
        text = (body.text or "").strip()
        if len(text) < 5:
            return _err(400, "too_short")
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")
        if not await _channel_gate_ok(tg_id):
            return _err(403, "channel_required", channel_url=settings.required_channel_url)

        category = body.category if body.category in ("bug_report", "key_not_work", "other") else "other"
        if category in ("bug_report", "key_not_work") and len(text) < MIN_TICKET_LENGTH:
            return _err(400, "details_too_short", min_length=MIN_TICKET_LENGTH)
        protocol = body.protocol if body.protocol in ("awg", "happ") else None
        category_label = {
            "bug_report": "🐛 баг репорт",
            "key_not_work": "🔑 не работает ключ",
            "other": "💬 другое",
        }[category]
        if protocol:
            category_label += f" ({'happ' if protocol == 'happ' else 'amneziawg'})"
        ticket_text = f"{category_label}: {text}" if text else category_label

        async with db._pool.acquire() as conn:
            async with conn.transaction():
                ticket_id = await conn.fetchval(
                    "INSERT INTO tickets (tg_id, message_text, survey_data, status, created_at) "
                    "VALUES ($1, $2, $3, 'open', NOW()) RETURNING id",
                    tg_id, ticket_text, json.dumps({"source": "mobile"}),
                )
                await conn.execute(
                    "INSERT INTO support_ticket_messages (ticket_id, tg_id, sender, message_text) "
                    "VALUES ($1, $2, 'user', $3)",
                    int(ticket_id), tg_id, text,
                )
        # Заголовок обязан совпадать с форматом uebot (группа ищет
        # «id: <tg_id>» в цитируемом сообщении), чтобы ответ админа дошёл
        # до пользователя.
        username = re.sub(r"[^A-Za-z0-9_]", "", str(user.get("username") or "user"))[:32] or "user"
        group_text = (
            f"🎫 <b>[тикет] @{username} | id: {tg_id}</b>\n\n"
            f"📋 категория: {category_label} (веб-кабинет)\n"
            f"📝 детали:\n{html.escape(text)}"
        )
        if settings.support_group_id and settings.bot_token:
            try:
                await _bot_api("sendMessage", {
                    "chat_id": settings.support_group_id,
                    "text": group_text,
                    "parse_mode": "HTML",
                })
            except Exception as send_error:
                # Тикет в БД уже есть — админы достанут его из /admin.
                logger.error("[TG] support forward failed for %s: %s", tg_id, send_error)
        return {"ok": True, "ticket_id": int(ticket_id or 0)}

    @router.post("/api/tg/support/messages")
    async def tg_support_message(body: SupportMessageBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        text = body.text.strip()
        if not text:
            return _err(400, "too_short")
        if not check_rate_limit(f"tg:{tg_id}", "support_message", limit=12, period=600):
            return _err(429, "rate_limited")
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")

        async with db._pool.acquire() as conn:
            async with conn.transaction():
                ticket = await conn.fetchrow(
                    "SELECT id FROM tickets WHERE id=$1 AND tg_id=$2 AND status='open' FOR UPDATE",
                    body.ticket_id,
                    tg_id,
                )
                if ticket is None:
                    return _err(404, "ticket_not_open")
                row = await conn.fetchrow(
                    "INSERT INTO support_ticket_messages (ticket_id, tg_id, sender, message_text) "
                    "VALUES ($1, $2, 'user', $3) RETURNING id, created_at",
                    body.ticket_id,
                    tg_id,
                    text,
                )

        username = re.sub(r"[^A-Za-z0-9_]", "", str(user.get("username") or "user"))[:32] or "user"
        if settings.support_group_id and settings.bot_token:
            forwarded = True
            try:
                await _bot_api("sendMessage", {
                    "chat_id": settings.support_group_id,
                    "text": (
                        f"🎫 <b>[тикет #{body.ticket_id}] @{username} | id: {tg_id}</b>\n\n"
                        f"📨 сообщение из приложения:\n{html.escape(text)}"
                    ),
                    "parse_mode": "HTML",
                })
            except Exception as send_error:
                logger.error("[TG] support reply forward failed for %s: %s", tg_id, send_error)
                forwarded = False
        else:
            forwarded = False
        return {"ok": True, "forwarded": forwarded, "message": {
            "id": int(row["id"]),
            "sender": "user",
            "text": text,
            "created_at": _iso(row["created_at"]),
        }}

    @router.post("/api/tg/support/close")
    async def tg_support_close(body: SupportCloseBody, r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "support_close", limit=4, period=600):
            return _err(429, "rate_limited")
        async with db._pool.acquire() as conn:
            closed = await conn.fetchrow(
                "UPDATE tickets SET status='closed', closed_at=NOW() "
                "WHERE id=$1 AND tg_id=$2 AND status='open' RETURNING id",
                body.ticket_id,
                tg_id,
            )
        if closed is None:
            return _err(404, "ticket_not_open")
        user = await _fetch_user(tg_id)
        username = re.sub(r"[^A-Za-z0-9_]", "", str((user or {}).get("username") or "user"))[:32] or "user"
        if settings.support_group_id and settings.bot_token:
            try:
                await _bot_api("sendMessage", {
                    "chat_id": settings.support_group_id,
                    "text": f"🔒 тикет #{body.ticket_id} от @{username} (id: {tg_id}) закрыт пользователем из приложения",
                })
            except Exception as send_error:
                logger.error("[TG] support close forward failed for %s: %s", tg_id, send_error)
        return {"ok": True, "ticket_id": body.ticket_id, "status": "closed"}
