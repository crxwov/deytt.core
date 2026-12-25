"""Read-only ledger for payment callbacks recorded by the bot."""

from datetime import UTC, datetime

from fastapi import Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

from app.database import db
from app.logging_config import get_logger
from app.routers._shared.admin import _admin_api_guard, _admin_page_allowed
from app.routers.shared import templates

PAGE_SIZE = 50
STATUSES = {"all", "needs_review", "recorded", "reversed", "unknown"}
PROVIDERS = {"all", "stars", "platega"}
logger = get_logger("admin-payments")


def _payment_json(row: dict) -> dict:
    transaction_id = str(row["telegram_charge_id"])
    provider = "platega" if transaction_id.startswith("platega:") else "stars"
    paid_amount = row.get("paid_amount")
    currency = row.get("currency")
    amount_source = "confirmed"
    legacy_tariff_amount = None
    if paid_amount is None and provider == "stars":
        paid_amount, currency = row["stars_amount"], "XTR"
        amount_source = "legacy_stars"
    elif paid_amount is None:
        amount_source = "legacy_tariff"
        legacy_tariff_amount = str(row["stars_amount"])

    created_at = row.get("created_at")
    reversed_at = row.get("reversed_at")
    return {
        "id": int(row["id"]),
        "tg_id": int(row["tg_id"]),
        "username": str(row.get("username") or ""),
        "first_name": str(row.get("first_name") or ""),
        "provider": provider,
        "transaction_id": transaction_id,
        "tariff_code": str(row["tariff_code"]),
        "paid_amount": str(paid_amount) if paid_amount is not None else None,
        "currency": str(currency) if currency else None,
        "amount_source": amount_source,
        "legacy_tariff_amount": legacy_tariff_amount,
        "created_at": created_at.isoformat() if created_at else None,
        "reversed_at": reversed_at.isoformat() if reversed_at else None,
        "status": "reversed" if reversed_at else str(row.get("entitlement_status") or "unknown"),
        "entitlement_status": str(row.get("entitlement_status") or "unknown"),
        "entitlement_issue": str(row["entitlement_issue"]) if row.get("entitlement_issue") else None,
    }


def register(app):
    @app.get("/payments", response_class=HTMLResponse)
    async def payments_page(r: Request):
        if not _admin_page_allowed(r):
            return HTMLResponse("недостаточно прав", status_code=403)
        session = db.get_session(r) or {}
        return templates.TemplateResponse(
            r,
            "payment_ledger.html",
            {"request": r, "csrf_token": session.get("csrf", "")},
        )

    @app.get("/api/payments")
    async def payment_rows(
        r: Request,
        status: str = Query(default="needs_review", max_length=24),
        provider: str = Query(default="all", max_length=16),
        q: str = Query(default="", max_length=100),
        page: int = Query(default=1, ge=1, le=10000),
    ):
        _, error = _admin_api_guard(r, require_csrf=False)
        if error:
            return error
        if status not in STATUSES or provider not in PROVIDERS:
            return JSONResponse({"error": "некорректный фильтр"}, status_code=422)

        search = q.strip()
        source = (
            "FROM payments p LEFT JOIN tg_users u ON u.tg_id=p.tg_id "
        )
        where = (
            "WHERE ($1='all' OR ($1='reversed' AND p.reversed_at IS NOT NULL) "
            "OR ($1 NOT IN ('all', 'reversed') AND p.reversed_at IS NULL "
            "AND COALESCE(p.entitlement_status, 'unknown')=$1)) "
            "AND ($2='all' OR CASE WHEN p.telegram_charge_id LIKE 'platega:%' "
            "THEN 'platega' ELSE 'stars' END=$2) "
            "AND ($3='' OR POSITION(lower($3) IN CAST(p.tg_id AS TEXT)) > 0 "
            "OR POSITION(lower($3) IN lower(COALESCE(u.username, ''))) > 0 "
            "OR POSITION(lower($3) IN lower(COALESCE(u.first_name, ''))) > 0 "
            "OR POSITION(lower($3) IN lower(p.telegram_charge_id)) > 0)"
        )
        try:
            async with db._pool.acquire() as conn:
                total = await conn.fetchval(
                    "SELECT COUNT(*) " + source + where, status, provider, search,
                )
                total = int(total or 0)
                last_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
                result_page = min(page, last_page)
                rows = await conn.fetch(
                    "SELECT p.id, p.tg_id, u.username, u.first_name, p.telegram_charge_id, "
                    "p.tariff_code, p.stars_amount, p.paid_amount, p.currency, p.created_at, "
                    "p.reversed_at, p.entitlement_status, p.entitlement_issue "
                    + source + where
                    + " ORDER BY p.created_at DESC, p.id DESC LIMIT $4 OFFSET $5",
                    status, provider, search, PAGE_SIZE, (result_page - 1) * PAGE_SIZE,
                )
        except Exception as exc:
            logger.error("payment ledger query failed: %s", type(exc).__name__)
            return JSONResponse(
                {"error": "реестр платежей временно недоступен"}, status_code=503,
            )

        return {
            "payments": [_payment_json(row) for row in rows],
            "page": result_page,
            "page_size": PAGE_SIZE,
            "total": total,
            "generated_at": datetime.now(UTC).isoformat(),
            "source": "записи подтверждённых callback в базе бота",
        }
