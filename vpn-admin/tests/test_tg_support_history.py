from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.tg import register, support

_DEFAULT_USER = object()


class _Connection:
    def __init__(self, tickets, messages):
        self.tickets = tickets
        self.messages = messages
        self.queries = []

    async def fetch(self, query, *args):
        self.queries.append((query, args))
        if "FROM tickets" in query:
            owner_id = args[0]
            return sorted(
                (ticket for ticket in self.tickets.values() if ticket["tg_id"] == owner_id),
                key=lambda ticket: (ticket["created_at"], ticket["id"]),
                reverse=True,
            )[:50]
        if "FROM support_ticket_messages" in query:
            ticket_id, owner_id = args
            messages = [
                message for message in self.messages
                if message["ticket_id"] == ticket_id and message["tg_id"] == owner_id
            ]
            if "delivery_status='delivered'" in query:
                messages = [
                    message for message in messages
                    if message["sender"] != "support"
                    or message.get("delivery_status", "delivered") == "delivered"
                ]
            return messages
        return []

    async def fetchrow(self, query, *args):
        self.queries.append((query, args))
        if "FROM tickets" not in query:
            return None
        if "WHERE id=$1 AND tg_id=$2" in query:
            ticket_id, owner_id = args
            ticket = self.tickets.get(ticket_id)
            return ticket if ticket and ticket["tg_id"] == owner_id else None
        owner_id = args[0]
        rows = [ticket for ticket in self.tickets.values() if ticket["tg_id"] == owner_id]
        return max(rows, key=lambda ticket: (ticket["created_at"], ticket["id"])) if rows else None


class _Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *args):
        return None


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _Acquire(self.connection)


def _ticket(ticket_id, tg_id, *, created_at, message_text):
    return {
        "id": ticket_id,
        "tg_id": tg_id,
        "status": "open",
        "message_text": message_text,
        "created_at": created_at,
    }


def _client(monkeypatch, tickets=None, messages=None, user=_DEFAULT_USER):
    connection = _Connection(tickets or {}, messages or [])
    monkeypatch.setattr(support.db, "_pool", _Pool(connection))

    async def authenticated(request):
        return 123, None

    async def fetch_user(tg_id):
        if user is not _DEFAULT_USER:
            return user
        return {"tg_id": tg_id, "blocked_at": None}

    monkeypatch.setattr(support, "_require_tg_id", authenticated)
    monkeypatch.setattr(support, "_fetch_user", fetch_user)
    app = FastAPI()
    register(app)
    return TestClient(app), connection


def test_support_history_routes_are_registered():
    app = FastAPI()
    register(app)

    assert "/api/tg/support/tickets" in app.openapi()["paths"]
    assert "ticket_id" in app.openapi()["paths"]["/api/tg/support"]["get"]["parameters"][0]["name"]


def test_ticket_list_is_owner_scoped_limited_and_returns_plain_previews(monkeypatch):
    now = datetime.now(timezone.utc)
    tickets = {
        index: _ticket(index, 123, created_at=now - timedelta(minutes=index), message_text="x" * 120)
        for index in range(1, 56)
    }
    tickets[999] = _ticket(999, 456, created_at=now, message_text="other owner")
    client, connection = _client(monkeypatch, tickets=tickets)

    response = client.get("/api/tg/support/tickets")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["tickets"]) == 50
    assert set(payload["tickets"][0]) == {"id", "status", "created_at", "preview"}
    assert len(payload["tickets"][0]["preview"]) == 80
    query, args = connection.queries[0]
    assert "WHERE tg_id=$1" in query and "LIMIT 50" in query
    assert args == (123,)
    assert all(ticket["id"] != 999 for ticket in payload["tickets"])


def test_selected_ticket_returns_the_existing_thread_shape(monkeypatch):
    now = datetime.now(timezone.utc)
    ticket = _ticket(17, 123, created_at=now, message_text="original question")
    messages = [{
        "id": 81,
        "ticket_id": 17,
        "tg_id": 123,
        "sender": "user",
        "message_text": "original question",
        "created_at": now,
    }]
    client, connection = _client(monkeypatch, tickets={17: ticket}, messages=messages)

    response = client.get("/api/tg/support?ticket_id=17")

    assert response.status_code == 200
    assert response.json() == {
        "ticket": {"id": 17, "status": "open"},
        "messages": [{
            "id": 81,
            "sender": "user",
            "text": "original question",
            "created_at": support._iso(now),
        }],
    }
    assert connection.queries[0][1] == (17, 123)
    assert "WHERE id=$1 AND tg_id=$2" in connection.queries[0][0]


def test_customer_thread_hides_support_messages_without_confirmed_delivery(monkeypatch):
    now = datetime.now(timezone.utc)
    ticket = _ticket(18, 123, created_at=now, message_text="question")
    messages = [
        {"id": 82, "ticket_id": 18, "tg_id": 123, "sender": "user", "message_text": "question", "created_at": now},
        {"id": 83, "ticket_id": 18, "tg_id": 123, "sender": "support", "message_text": "delivered", "delivery_status": "delivered", "created_at": now},
        {"id": 84, "ticket_id": 18, "tg_id": 123, "sender": "support", "message_text": "uncertain", "delivery_status": "verification_required", "created_at": now},
        {"id": 85, "ticket_id": 18, "tg_id": 123, "sender": "support", "message_text": "failed", "delivery_status": "failed", "created_at": now},
    ]
    client, _ = _client(monkeypatch, tickets={18: ticket}, messages=messages)

    response = client.get("/api/tg/support?ticket_id=18")

    assert response.status_code == 200
    assert [message["text"] for message in response.json()["messages"]] == ["question", "delivered"]


def test_foreign_or_missing_ticket_returns_same_not_found_error(monkeypatch):
    now = datetime.now(timezone.utc)
    tickets = {17: _ticket(17, 456, created_at=now, message_text="private")}
    client, _ = _client(monkeypatch, tickets=tickets)

    response = client.get("/api/tg/support?ticket_id=17")

    assert response.status_code == 404
    assert response.json() == {"error": "ticket_not_found"}


def test_omitted_ticket_id_keeps_latest_ticket_contract(monkeypatch):
    now = datetime.now(timezone.utc)
    older = _ticket(10, 123, created_at=now - timedelta(days=1), message_text="old")
    latest = _ticket(11, 123, created_at=now, message_text="latest question")
    client, _ = _client(monkeypatch, tickets={10: older, 11: latest})

    response = client.get("/api/tg/support")

    assert response.status_code == 200
    assert response.json() == {
        "ticket": {"id": 11, "status": "open"},
        "messages": [{
            "id": 0,
            "sender": "user",
            "text": "latest question",
            "created_at": support._iso(now),
        }],
    }


@pytest.mark.parametrize("path", ["/api/tg/support/tickets", "/api/tg/support"])
@pytest.mark.parametrize(
    ("user", "status", "error"),
    [
        (None, 404, "not_registered"),
        ({"tg_id": 123, "blocked_at": datetime.now(timezone.utc)}, 403, "blocked"),
    ],
)
def test_history_endpoints_require_registered_unblocked_user(monkeypatch, path, user, status, error):
    client, _ = _client(monkeypatch, user=user)

    response = client.get(path)

    assert response.status_code == status
    assert response.json() == {"error": error}
