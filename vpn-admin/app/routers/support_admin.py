"""Admin inbox for the shared Telegram and Mini App support tickets."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.database import db
from app.routers._shared.admin import _admin_api_guard, _admin_page_allowed
from app.routers.shared import templates
from app.routers.tg.bot_api import _bot_api
from app.logging_config import get_logger

PAGE_SIZE = 50
MAX_REPLY_LENGTH = 4000
logger = get_logger("admin-support")


class SupportReplyBody(BaseModel):
    request_id: UUID
    text: str = Field(min_length=1, max_length=MAX_REPLY_LENGTH)


class SupportDeliveryBody(BaseModel):
    delivery_status: Literal["delivered", "failed"]


def _message_json(row: dict) -> dict:
    created_at = row.get("created_at")
    return {
        "id": int(row["id"]),
        "sender": str(row["sender"]),
        "text": str(row["message_text"]),
        "created_at": created_at.isoformat() if created_at else None,
        "delivery_status": str(row.get("delivery_status") or "delivered"),
        "admin_username": row.get("admin_username"),
        "request_id": str(row["idempotency_key"]) if row.get("idempotency_key") else None,
    }


def register(app):
    @app.get("/support", response_class=HTMLResponse)
    async def support_page(r: Request):
        if not _admin_page_allowed(r):
            return HTMLResponse("недостаточно прав", status_code=403)
        session = db.get_session(r) or {}
        return templates.TemplateResponse(
            r,
            "support.html",
            {"request": r, "csrf_token": session.get("csrf", "")},
        )

    @app.get("/api/support/tickets")
    async def support_tickets(
        r: Request,
        status: str = "open",
        q: str = Query(default="", max_length=100),
        page: int = Query(default=1, ge=1),
    ):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        if status not in {"open", "closed", "all"}:
            return JSONResponse({"error": "некорректный статус"}, status_code=422)

        search = q.strip()
        source = (
            "FROM tickets t LEFT JOIN tg_users u ON u.tg_id=t.tg_id "
            "LEFT JOIN LATERAL (SELECT m.created_at FROM support_ticket_messages m "
            "WHERE m.ticket_id=t.id ORDER BY m.id DESC LIMIT 1) latest ON TRUE "
        )
        where = (
            "WHERE ($1='all' OR t.status=$1) AND ($2='' "
            "OR POSITION(lower($2) IN CAST(t.id AS TEXT)) > 0 "
            "OR POSITION(lower($2) IN CAST(t.tg_id AS TEXT)) > 0 "
            "OR POSITION(lower($2) IN lower(COALESCE(u.username, ''))) > 0 "
            "OR POSITION(lower($2) IN lower(COALESCE(u.first_name, ''))) > 0 "
            "OR POSITION(lower($2) IN lower(COALESCE(t.message_text, ''))) > 0)"
        )
        async with db._pool.acquire() as conn:
            total = await conn.fetchval("SELECT COUNT(DISTINCT t.id) " + source + where, status, search)
            rows = await conn.fetch(
                "SELECT t.id, t.tg_id, t.status, t.message_text, t.created_at, t.closed_at, "
                "u.username, u.first_name, COALESCE(latest.created_at, t.created_at) AS updated_at "
                + source + where
                + " ORDER BY updated_at DESC, t.id DESC LIMIT $3 OFFSET $4",
                status,
                search,
                PAGE_SIZE,
                (page - 1) * PAGE_SIZE,
            )
        return {
            "tickets": [
                {
                    "id": int(row["id"]),
                    "tg_id": int(row["tg_id"]),
                    "username": str(row.get("username") or ""),
                    "first_name": str(row.get("first_name") or ""),
                    "status": str(row["status"]),
                    "preview": str(row.get("message_text") or "")[:120],
                    "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
                    "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
                }
                for row in rows
            ],
            "page": page,
            "page_size": PAGE_SIZE,
            "total": int(total or 0),
        }

    @app.get("/api/support/tickets/{ticket_id}")
    async def support_ticket_detail(r: Request, ticket_id: int):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        async with db._pool.acquire() as conn:
            ticket = await conn.fetchrow(
                "SELECT t.id, t.tg_id, t.status, t.message_text, "
                "t.created_at, t.closed_at, u.username, u.first_name "
                "FROM tickets t LEFT JOIN tg_users u ON u.tg_id=t.tg_id WHERE t.id=$1",
                ticket_id,
            )
            if ticket is None:
                return JSONResponse({"error": "обращение не найдено"}, status_code=404)
            rows = await conn.fetch(
                "SELECT m.id, m.sender, m.message_text, m.delivery_status, m.created_at, m.idempotency_key, "
                "su.username AS admin_username FROM support_ticket_messages m "
                "LEFT JOIN users su ON su.id=m.admin_user_id "
                "WHERE m.ticket_id=$1 ORDER BY m.id",
                ticket_id,
            )

        messages = [_message_json(row) for row in rows]
        if ticket.get("message_text") and not any(message["sender"] == "user" for message in messages):
            messages.insert(0, {
                "id": 0,
                "sender": "user",
                "text": str(ticket["message_text"]),
                "created_at": ticket["created_at"].isoformat() if ticket.get("created_at") else None,
                "delivery_status": "delivered",
                "admin_username": None,
            })
        return {
            "ticket": {
                "id": int(ticket["id"]),
                "tg_id": int(ticket["tg_id"]),
                "username": str(ticket.get("username") or ""),
                "first_name": str(ticket.get("first_name") or ""),
                "status": str(ticket["status"]),
                "created_at": ticket["created_at"].isoformat() if ticket.get("created_at") else None,
                "closed_at": ticket["closed_at"].isoformat() if ticket.get("closed_at") else None,
            },
            "messages": messages,
        }

    @app.post("/api/support/tickets/{ticket_id}/reply")
    async def reply_to_ticket(r: Request, ticket_id: int, body: SupportReplyBody):
        session, error = _admin_api_guard(r)
        if error:
            return error
        text = body.text.strip()
        if not text:
            return JSONResponse({"error": "сообщение не может быть пустым"}, status_code=422)
        if len(text.encode("utf-16-le")) // 2 > MAX_REPLY_LENGTH:
            return JSONResponse({"error": "сообщение превышает лимит Telegram"}, status_code=422)

        async with db._pool.acquire() as conn:
            async with conn.transaction():
                existing = await conn.fetchrow(
                    "SELECT id, ticket_id, tg_id, message_text, delivery_status, created_at, idempotency_key, "
                    "admin_user_id FROM support_ticket_messages WHERE idempotency_key=$1",
                    body.request_id,
                )
                if existing:
                    if (
                        int(existing["ticket_id"]) != ticket_id
                        or str(existing["message_text"]) != text
                    ):
                        return JSONResponse({"error": "идентификатор запроса уже использован"}, status_code=409)
                    message = existing
                    should_send = False
                else:
                    ticket = await conn.fetchrow(
                        "SELECT id, tg_id FROM tickets WHERE id=$1 AND status='open' FOR UPDATE",
                        ticket_id,
                    )
                    if ticket is None:
                        return JSONResponse({"error": "обращение не найдено или уже закрыто"}, status_code=409)
                    message = await conn.fetchrow(
                        "INSERT INTO support_ticket_messages "
                        "(ticket_id, tg_id, sender, message_text, delivery_status, idempotency_key, admin_user_id) "
                        "VALUES ($1, $2, 'support', $3, 'pending', $4, $5) "
                        "ON CONFLICT (idempotency_key) DO NOTHING "
                        "RETURNING id, ticket_id, tg_id, sender, message_text, delivery_status, created_at, idempotency_key, admin_user_id",
                        ticket_id,
                        int(ticket["tg_id"]),
                        text,
                        body.request_id,
                        session.get("user_id"),
                    )
                    should_send = message is not None
                    if message is None:
                        message = await conn.fetchrow(
                            "SELECT id, ticket_id, tg_id, sender, message_text, delivery_status, idempotency_key, "
                            "created_at, admin_user_id FROM support_ticket_messages WHERE idempotency_key=$1",
                            body.request_id,
                        )
                        if (
                            message is None
                            or int(message["ticket_id"]) != ticket_id
                            or str(message["message_text"]) != text
                        ):
                            return JSONResponse({"error": "идентификатор запроса уже использован"}, status_code=409)

        if should_send:
            try:
                await _bot_api("sendMessage", {"chat_id": int(message["tg_id"]), "text": text})
            except Exception as exc:
                try:
                    async with db._pool.acquire() as conn:
                        message = await conn.fetchrow(
                            "UPDATE support_ticket_messages SET delivery_status='verification_required' "
                            "WHERE id=$1 AND delivery_status='pending' "
                            "RETURNING id, ticket_id, tg_id, sender, message_text, delivery_status, created_at, idempotency_key, admin_user_id",
                            int(message["id"]),
                        ) or message
                except Exception as mark_exc:
                    logger.warning("Failed to mark ticket reply unresolved: %s", type(mark_exc).__name__)
                logger.warning("Reply delivery unresolved for ticket %s (%s)", ticket_id, type(exc).__name__)
                return JSONResponse({"message": _message_json(message)}, status_code=202)
            try:
                async with db._pool.acquire() as conn:
                    message = await conn.fetchrow(
                        "UPDATE support_ticket_messages SET delivery_status='delivered' "
                        "WHERE id=$1 AND delivery_status='pending' "
                        "RETURNING id, ticket_id, tg_id, sender, message_text, delivery_status, created_at, idempotency_key, admin_user_id",
                        int(message["id"]),
                    ) or message
            except Exception:
                # The saved pending row prevents a duplicate send if Telegram accepted it.
                return JSONResponse({"message": _message_json(message)}, status_code=202)

        message = dict(message)
        message["delivery_status"] = str(message.get("delivery_status") or "pending")
        return JSONResponse({"message": _message_json(message)}, status_code=200 if message["delivery_status"] == "delivered" else 202)

    @app.post("/api/support/messages/{message_id}/delivery")
    async def resolve_delivery(r: Request, message_id: int, body: SupportDeliveryBody):
        _, error = _admin_api_guard(r)
        if error:
            return error
        async with db._pool.acquire() as conn:
            message = await conn.fetchrow(
                "UPDATE support_ticket_messages SET delivery_status=$1 "
                "WHERE id=$2 AND sender='support' "
                "AND delivery_status IN ('pending', 'verification_required') "
                "RETURNING id, ticket_id, tg_id, sender, message_text, delivery_status, created_at, admin_user_id",
                body.delivery_status,
                message_id,
            )
            if message is None:
                message = await conn.fetchrow(
                    "SELECT id, sender, delivery_status FROM support_ticket_messages WHERE id=$1",
                    message_id,
                )
                if message is None:
                    return JSONResponse({"error": "сообщение не найдено"}, status_code=404)
                if message["sender"] != "support" or message["delivery_status"] != body.delivery_status:
                    return JSONResponse({"error": "статус доставки уже изменён"}, status_code=409)
                return {"message": {"id": int(message_id), "delivery_status": body.delivery_status}}
        return {"message": _message_json(message)}

    @app.post("/api/support/tickets/{ticket_id}/close")
    async def close_ticket(r: Request, ticket_id: int):
        _, error = _admin_api_guard(r)
        if error:
            return error
        async with db._pool.acquire() as conn:
            async with conn.transaction():
                open_ticket = await conn.fetchrow(
                    "SELECT id FROM tickets WHERE id=$1 AND status='open' FOR UPDATE",
                    ticket_id,
                )
                if open_ticket is None:
                    return JSONResponse({"error": "обращение не найдено или уже закрыто"}, status_code=409)
                unresolved = await conn.fetchrow(
                    "SELECT EXISTS(SELECT 1 FROM support_ticket_messages "
                    "WHERE ticket_id=$1 AND sender='support' "
                    "AND delivery_status IN ('pending', 'verification_required')) AS unresolved",
                    ticket_id,
                )
                if unresolved and unresolved["unresolved"]:
                    return JSONResponse({"error": "сначала подтвердите доставку ответов"}, status_code=409)
                ticket = await conn.fetchrow(
                    "UPDATE tickets SET status='closed', closed_at=NOW() "
                    "WHERE id=$1 AND status='open' RETURNING id, status, closed_at",
                    ticket_id,
                )
        if ticket is None:
            return JSONResponse({"error": "обращение не найдено или уже закрыто"}, status_code=409)
        return {
            "ticket": {
                "id": int(ticket["id"]),
                "status": str(ticket["status"]),
                "closed_at": ticket["closed_at"].isoformat() if ticket.get("closed_at") else None,
            }
        }
