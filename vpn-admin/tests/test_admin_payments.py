from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import time

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import Response

from app.database import db
from app.routers import payments_admin
from app.routers._shared.admin import role_allows_path
from app.security import is_sensitive_admin_read


class _Connection:
    def __init__(self, rows=None, total=0, fail=False):
        self.rows = rows or []
        self.total = total
        self.fail = fail
        self.calls = []

    async def fetchval(self, query, *args):
        self.calls.append((query, args))
        if self.fail:
            raise RuntimeError("database unavailable")
        return self.total

    async def fetch(self, query, *args):
        self.calls.append((query, args))
        if self.fail:
            raise RuntimeError("database unavailable")
        return self.rows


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


def _row(*, paid_amount=Decimal("201.92"), currency="RUB"):
    return {
        "id": 7,
        "tg_id": 42001,
        "username": "buyer",
        "first_name": "Buyer",
        "telegram_charge_id": "platega:provider-tx",
        "tariff_code": "pro",
        "stars_amount": 198,
        "paid_amount": paid_amount,
        "currency": currency,
        "created_at": datetime(2026, 11, 3, 10, tzinfo=timezone.utc),
        "reversed_at": None,
        "entitlement_status": "needs_review",
        "entitlement_issue": "user_missing",
    }


def _app():
    app = FastAPI()
    admin = APIRouter(prefix="/admin")
    payments_admin.register(admin)
    app.include_router(admin)
    return app


def test_application_router_includes_payment_page_and_api(monkeypatch):
    from app.routers import register_routes

    app = FastAPI()
    register_routes(app)
    monkeypatch.setattr(db, "get_session", lambda _request: None)
    client = TestClient(app)

    assert client.get("/admin/payments").status_code == 403
    assert client.get("/admin/api/payments").status_code == 401


def test_payment_page_and_api_are_owner_only_sensitive_reads():
    for path in ("/admin/payments", "/admin/api/payments"):
        assert role_allows_path("owner", "GET", path)
        assert role_allows_path("admin", "GET", path)
        assert not role_allows_path("support", "GET", path)
        assert not role_allows_path("network_operator", "GET", path)
        assert not role_allows_path("observer", "GET", path)
        assert is_sensitive_admin_read(path)


def test_payment_routes_are_registered_and_page_renders_for_owner(monkeypatch):
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "role": "owner", "mfa_verified": True, "csrf": "csrf-token",
    })

    response = TestClient(_app()).get("/admin/payments")

    assert response.status_code == 200
    assert 'href="/admin/payments"' in response.text
    assert "реестр платежей" in response.text
    assert "Незаписанные ожидающие" in response.text
    assert '<option value="all" selected>все записи</option>' in response.text
    assert "/admin/static/js/payment-ledger.js" in response.text
    payment_js = Path(__file__).resolve().parents[1] / "static" / "js" / "payment-ledger.js"
    assert "params.get('status') || 'all'" in payment_js.read_text(encoding="utf-8")


def test_api_binds_filters_paginates_and_returns_provider_amount(monkeypatch):
    connection = _Connection(rows=[_row()], total=61)
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "role": "owner", "mfa_verified": True,
    })
    monkeypatch.setattr(db, "_pool", _Pool(connection))

    response = TestClient(_app()).get(
        "/admin/api/payments?status=needs_review&provider=platega&q=42001&page=2"
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 61
    assert data["page"] == 2 and data["page_size"] == 50
    assert data["payments"][0]["paid_amount"] == "201.92"
    assert data["payments"][0]["currency"] == "RUB"
    assert data["payments"][0]["entitlement_status"] == "needs_review"
    assert connection.calls[0][1] == ("needs_review", "platega", "42001")
    assert connection.calls[1][1] == ("needs_review", "platega", "42001", 50, 50)
    assert "42001" not in connection.calls[0][0]


def test_legacy_platega_amount_is_labeled_as_tariff_price(monkeypatch):
    connection = _Connection(rows=[_row(paid_amount=None, currency=None)], total=1)
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "role": "owner", "mfa_verified": True,
    })
    monkeypatch.setattr(db, "_pool", _Pool(connection))

    response = TestClient(_app()).get("/admin/api/payments?status=all")

    assert response.status_code == 200
    payment = response.json()["payments"][0]
    assert payment["paid_amount"] is None
    assert payment["amount_source"] == "legacy_tariff"
    assert payment["legacy_tariff_amount"] == "198"


def test_database_failure_does_not_return_an_empty_ledger(monkeypatch):
    connection = _Connection(fail=True)
    monkeypatch.setattr(db, "get_session", lambda _request: {
        "role": "owner", "mfa_verified": True,
    })
    monkeypatch.setattr(db, "_pool", _Pool(connection))

    response = TestClient(_app(), raise_server_exceptions=False).get("/admin/api/payments")

    assert response.status_code >= 500
    assert response.headers.get("content-type", "").startswith("application/json")
    assert "payments" not in response.json()


def test_payment_ui_uses_semantic_headings_and_text_only_rendering():
    root = Path(__file__).resolve().parents[1]
    template = (root / "templates/payment_ledger.html").read_text(encoding="utf-8")
    script = (root / "static/js/payment-ledger.js").read_text(encoding="utf-8")
    css = (root / "static/css/payment-ledger.css").read_text(encoding="utf-8")

    assert '<table class="payment-table"' in template
    assert '<th scope="col">пользователь</th>' in template
    assert 'aria-live="polite"' in template
    assert 'aria-label="реестр платежей"' in template
    assert ".textContent" in script
    assert "innerHTML" not in script
    assert "dataset.label" in script
    assert "@media (max-width: 900px)" in css
    assert ".payment-amount { white-space: normal; }" in css
    assert ".payment-table td::before" in css


@pytest.mark.asyncio
async def test_payment_api_requires_recent_step_up_and_audits_reads(monkeypatch):
    from app.database import db
    from app.security import AdminSessionMiddleware

    current = {
        "user_id": 1, "role": "owner", "mfa_verified": True,
        "csrf": "csrf", "step_up_until": 0,
    }
    audit = []

    async def resolve(_token):
        return dict(current)

    async def append(event_type, **values):
        audit.append((event_type, values))

    monkeypatch.setattr(db, "resolve_session", resolve)
    monkeypatch.setattr(db, "append_admin_audit_event", append)
    request = Request({
        "type": "http", "method": "GET", "path": "/admin/api/payments",
        "headers": [(b"cookie", b"session_token=opaque")],
        "query_string": b"q=private-provider-id",
        "server": ("deytt.space", 443), "scheme": "https",
    })
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response(status_code=200)

    async def app(_scope, _receive, _send):
        return None

    middleware = AdminSessionMiddleware(app)
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 428
    assert not called

    current["step_up_at"] = time.time()
    current["step_up_until"] = current["step_up_at"] + 300
    response = await middleware.dispatch(request, call_next)
    assert response.status_code == 200
    assert called
    assert [event for event, _ in audit] == ["request_started", "request_completed"]
    assert all(values["route"] == "/admin/api/payments" for _, values in audit)
