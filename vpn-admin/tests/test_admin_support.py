from datetime import datetime, timezone
from pathlib import Path
import re
from uuid import uuid4

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app.database import db
from app._database.migrations import support_delivery
from app.routers import support_admin


class _Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None


class _Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        return None


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _Acquire(self.connection)


class _Connection:
    def __init__(self, tickets=None, messages=None):
        self.tickets = tickets or {}
        self.messages = messages or []
        self.queries = []
        self.next_message_id = 100

    def transaction(self):
        return _Transaction()

    async def fetchval(self, query, *args):
        self.queries.append((query, args))
        if "COUNT(DISTINCT t.id)" in query:
            status, search = args[:2]
            return sum(1 for ticket in self.tickets.values() if self._matches(ticket, status, search))
        return None


    async def fetch(self, query, *args):
        self.queries.append((query, args))
        if "FROM tickets" in query and "LEFT JOIN LATERAL" in query:
            status, search, limit, offset = args
            rows = [
                ticket.copy() for ticket in self.tickets.values()
                if self._matches(ticket, status, search)
            ]
            rows.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
            return rows[offset:offset + limit]
        if "FROM support_ticket_messages" in query:
            ticket_id = args[0]
            return sorted(
                [message.copy() for message in self.messages if message["ticket_id"] == ticket_id],
                key=lambda message: message["id"],
            )
        if "FROM tickets" in query:
            status, search, limit, offset = args
            rows = [
                ticket.copy() for ticket in self.tickets.values()
                if self._matches(ticket, status, search)
            ]
            rows.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
            return rows[offset:offset + limit]
        return []

    @staticmethod
    def _matches(ticket, status, search):
        if status != "all" and ticket["status"] != status:
            return False
        return not search or search in str(ticket["id"]) or search in str(ticket["tg_id"])

    async def fetchrow(self, query, *args):
        self.queries.append((query, args))
        if "INSERT INTO support_ticket_messages" in query:
            ticket_id, tg_id, text, request_id, admin_user_id = args
            message = {
                "id": self.next_message_id,
                "ticket_id": ticket_id,
                "tg_id": tg_id,
                "sender": "support",
                "message_text": text,
                "idempotency_key": request_id,
                "admin_user_id": admin_user_id,
                "delivery_status": "pending",
                "created_at": datetime.now(timezone.utc),
            }
            self.next_message_id += 1
            self.messages.append(message)
            return message
        if "WHERE idempotency_key=$1" in query:
            return next((m for m in self.messages if m["idempotency_key"] == args[0]), None)
        if "FROM tickets" in query:
            ticket = self.tickets.get(args[0])
            if "status='open'" in query and ticket and ticket["status"] != "open":
                return None
            return ticket.copy() if ticket else None
        if "UPDATE tickets" in query:
            ticket = self.tickets.get(args[0])
            unresolved = any(
                message["ticket_id"] == args[0]
                and message.get("delivery_status") in {"pending", "verification_required"}
                for message in self.messages
            )
            if ticket and ticket["status"] == "open" and not unresolved:
                ticket["status"] = "closed"
                ticket["closed_at"] = datetime.now(timezone.utc)
                return ticket
        if "SELECT EXISTS" in query:
            return {"unresolved": any(
                message["ticket_id"] == args[0]
                and message.get("delivery_status") in {"pending", "verification_required"}
                for message in self.messages
            )}
        if "UPDATE support_ticket_messages" in query:
            if len(args) == 1:
                message_id = args[0]
                delivery_status = "delivered" if "delivery_status='delivered'" in query else "verification_required"
            else:
                delivery_status, message_id = args
            message = next((m for m in self.messages if m["id"] == message_id), None)
            if message:
                message["delivery_status"] = delivery_status
            return message
        return None


class _MigrationConnection:
    def __init__(self):
        self.sql = ""

    async def execute(self, sql):
        self.sql = sql


def _ticket(ticket_id=17, status="open"):
    return {
        "id": ticket_id,
        "tg_id": 42001,
        "status": status,
        "message_text": "Не подключается VPN",
        "survey_data": {"source": "mobile"},
        "created_at": datetime.now(timezone.utc),
        "closed_at": None,
        "username": "vpn_user",
        "first_name": "Пользователь",
    }


def _contrast_ratio(foreground, background):
    def luminance(color):
        channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        channels = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
        return sum(channel * weight for channel, weight in zip(channels, (0.2126, 0.7152, 0.0722)))

    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _client(monkeypatch, tickets=None, messages=None, role="owner"):
    connection = _Connection(tickets=tickets, messages=messages)
    monkeypatch.setattr(support_admin.db, "_pool", _Pool(connection))
    monkeypatch.setattr(
        support_admin.db,
        "get_session",
        lambda _request: {"user_id": 9, "role": role, "mfa_verified": True, "csrf": "csrf-token"},
    )
    router = APIRouter(prefix="/admin")
    support_admin.register(router)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app), connection


@pytest.mark.asyncio
async def test_support_reply_is_sent_once_for_same_request_id(monkeypatch):
    client, connection = _client(monkeypatch, tickets={17: _ticket()})
    sent = []

    async def send(method, payload):
        sent.append((method, payload))
        return {"message_id": 991}

    monkeypatch.setattr(support_admin, "_bot_api", send)
    body = {"request_id": str(uuid4()), "text": "Проверьте, пожалуйста, подключение."}

    first = client.post("/admin/api/support/tickets/17/reply", json=body, headers={"X-CSRF-Token": "csrf-token"})
    second = client.post("/admin/api/support/tickets/17/reply", json=body, headers={"X-CSRF-Token": "csrf-token"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["message"]["delivery_status"] == "delivered"
    assert second.json()["message"]["id"] == first.json()["message"]["id"]
    assert len(sent) == 1
    assert sent[0][0] == "sendMessage"
    assert sent[0][1]["chat_id"] == 42001
    assert connection.messages[0]["admin_user_id"] == 9


def test_uncertain_reply_waits_for_manual_delivery_confirmation(monkeypatch):
    client, connection = _client(monkeypatch, tickets={17: _ticket()})

    async def send(_method, _payload):
        raise TimeoutError("response lost")

    monkeypatch.setattr(support_admin, "_bot_api", send)
    response = client.post(
        "/admin/api/support/tickets/17/reply",
        json={"request_id": str(uuid4()), "text": "Ответ пользователю"},
        headers={"X-CSRF-Token": "csrf-token"},
    )

    assert response.status_code == 202
    assert response.json()["message"]["delivery_status"] == "verification_required"
    assert connection.messages[0]["delivery_status"] == "verification_required"


def test_admin_can_resolve_uncertain_delivery_after_checking_telegram(monkeypatch):
    client, connection = _client(monkeypatch, tickets={17: _ticket()})

    async def send(_method, _payload):
        raise TimeoutError("response lost")

    monkeypatch.setattr(support_admin, "_bot_api", send)
    reply = client.post(
        "/admin/api/support/tickets/17/reply",
        json={"request_id": str(uuid4()), "text": "Ответ пользователю"},
        headers={"X-CSRF-Token": "csrf-token"},
    )
    resolved = client.post(
        f"/admin/api/support/messages/{reply.json()['message']['id']}/delivery",
        json={"delivery_status": "delivered"},
        headers={"X-CSRF-Token": "csrf-token"},
    )

    assert reply.status_code == 202
    assert resolved.status_code == 200
    assert resolved.json()["message"]["delivery_status"] == "delivered"
    assert connection.messages[0]["delivery_status"] == "delivered"


def test_reusing_request_id_with_different_text_does_not_send_again(monkeypatch):
    client, _ = _client(monkeypatch, tickets={17: _ticket()})
    sent = []

    async def send(method, payload):
        sent.append((method, payload))
        return {"message_id": 991}

    monkeypatch.setattr(support_admin, "_bot_api", send)
    request_id = str(uuid4())
    headers = {"X-CSRF-Token": "csrf-token"}
    first = client.post(
        "/admin/api/support/tickets/17/reply",
        json={"request_id": request_id, "text": "Первый ответ"},
        headers=headers,
    )
    second = client.post(
        "/admin/api/support/tickets/17/reply",
        json={"request_id": request_id, "text": "Другой ответ"},
        headers=headers,
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert len(sent) == 1


def test_closed_ticket_cannot_receive_reply_or_send_telegram_message(monkeypatch):
    client, connection = _client(monkeypatch, tickets={17: _ticket(status="closed")})
    sent = []

    async def send(*args):
        sent.append(args)

    monkeypatch.setattr(support_admin, "_bot_api", send)
    response = client.post(
        "/admin/api/support/tickets/17/reply",
        json={"request_id": str(uuid4()), "text": "Ответ"},
        headers={"X-CSRF-Token": "csrf-token"},
    )

    assert response.status_code == 409
    assert not sent
    assert not connection.messages


def test_support_inbox_page_is_available_to_support_role(monkeypatch):
    client, _ = _client(monkeypatch, role="support")

    response = client.get("/admin/support")

    assert response.status_code == 200
    assert "обращения" in response.text.lower()
    assert 'aria-labelledby="supportThreadSectionTitle"' in response.text
    assert '<h2 id="supportThreadSectionTitle" class="sr-only">история обращения</h2>' in response.text
    assert 'id="supportMessages" class="support-messages" aria-label="переписка" tabindex="0"' in response.text
    stylesheet = (Path(__file__).parents[1] / "static" / "css" / "support.css").read_text(encoding="utf-8")
    assert ".support-messages:focus-visible" in stylesheet


def test_delivery_status_text_meets_small_text_contrast_in_both_themes():
    stylesheet = (Path(__file__).parents[1] / "static" / "css" / "support.css").read_text(encoding="utf-8")
    dark_color = re.search(r"\.support-message-state\s*\{\s*color:\s*(#[\da-fA-F]{6})", stylesheet).group(1)
    light_color = re.search(
        r':root\[data-theme="light"\] \.support-message-state\s*\{\s*color:\s*(#[\da-fA-F]{6})',
        stylesheet,
    ).group(1)

    assert _contrast_ratio(dark_color, "#272e29") >= 4.5
    assert _contrast_ratio(light_color, "#f4f2ed") >= 4.5


def test_ticket_queue_paginates_on_the_server_and_searches_user_ids(monkeypatch):
    now = datetime.now(timezone.utc)
    tickets = {
        ticket_id: {**_ticket(ticket_id), "created_at": now.replace(microsecond=ticket_id)}
        for ticket_id in range(1, 54)
    }
    client, connection = _client(monkeypatch, tickets=tickets)

    response = client.get("/admin/api/support/tickets?status=open&page=2&q=42001")

    assert response.status_code == 200
    assert response.json()["total"] == 53
    assert response.json()["page_size"] == 50
    assert len(response.json()["tickets"]) == 3
    assert all(ticket["tg_id"] == 42001 for ticket in response.json()["tickets"])
    assert "LIMIT $3 OFFSET $4" in connection.queries[1][0]


def test_support_write_rejects_missing_csrf_before_send(monkeypatch):
    client, _ = _client(monkeypatch, tickets={17: _ticket()})
    sent = []

    async def send(*args):
        sent.append(args)

    monkeypatch.setattr(support_admin, "_bot_api", send)
    response = client.post(
        "/admin/api/support/tickets/17/reply",
        json={"request_id": str(uuid4()), "text": "Ответ"},
        headers={"X-CSRF-Token": "wrong"},
    )

    assert response.status_code == 403
    assert not sent


def test_admin_can_close_open_ticket(monkeypatch):
    client, connection = _client(monkeypatch, tickets={17: _ticket()})

    response = client.post("/admin/api/support/tickets/17/close", headers={"X-CSRF-Token": "csrf-token"})

    assert response.status_code == 200
    assert response.json()["ticket"]["status"] == "closed"
    assert connection.tickets[17]["status"] == "closed"


def test_ticket_cannot_close_until_uncertain_reply_is_resolved(monkeypatch):
    client, connection = _client(
        monkeypatch,
        tickets={17: _ticket()},
        messages=[{
            "id": 83,
            "ticket_id": 17,
            "tg_id": 42001,
            "sender": "support",
            "message_text": "Ответ",
            "delivery_status": "verification_required",
            "created_at": datetime.now(timezone.utc),
        }],
    )

    response = client.post("/admin/api/support/tickets/17/close", headers={"X-CSRF-Token": "csrf-token"})

    assert response.status_code == 409
    assert response.json()["error"] == "сначала подтвердите доставку ответов"
    assert connection.tickets[17]["status"] == "open"
    assert "FOR UPDATE" in connection.queries[0][0]


@pytest.mark.asyncio
async def test_delivery_migration_preserves_old_messages_and_guards_retry_keys():
    connection = _MigrationConnection()

    await support_delivery.apply(connection)

    assert "DEFAULT 'delivered'" in connection.sql
    assert "idempotency_key UUID" in connection.sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS" in connection.sql
    assert "admin_user_id INTEGER REFERENCES users(id)" in connection.sql
