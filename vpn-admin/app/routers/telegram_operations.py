"""Loopback operations readout and incident triage for the Telegram owner."""

from hashlib import sha256
from typing import Literal

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt

from app.database import db
from app.external_probe import probe_store, target_catalog
from app.external_probe_settings import get_probe_interval, set_probe_interval
from app.routers._shared.tg_proxies import _internal_token_ok


PATH = "/api/internal/telegram-operations"
PREFIX = "ops_incident:"


def _key(target: str) -> str:
    return PREFIX + sha256(target.encode()).hexdigest()


def _snapshot():
    return probe_store.snapshot(target_catalog())


class IncidentUpdate(BaseModel):
    target: str = Field(min_length=1, max_length=120)
    state: Literal["open", "taken", "closed"]


class IntervalUpdate(BaseModel):
    seconds: StrictInt = Field(ge=15, le=60)


def register(app):
    @app.get(PATH)
    async def status(request: Request):
        if not _internal_token_ok(request):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        rows = _snapshot()
        issues = {row["id"]: _key(row["id"]) for row in rows if row["state"] in {"error", "warning"}}
        async with db.connect() as connection:
            conn = connection.conn
            marks = await conn.fetch(
                "SELECT setting_key, setting_value FROM runtime_settings "
                "JOIN unnest($1::text[], $2::text[]) AS issue(target, key) ON setting_key=issue.key "
                "WHERE NOT EXISTS (SELECT 1 FROM external_probe_history "
                "WHERE target_id=issue.target AND status='ok' AND observed_at > updated_at)",
                list(issues), list(issues.values()),
            ) if issues else []
            mark_by_key = {mark["setting_key"]: mark["setting_value"] for mark in marks}
            for row in rows:
                row["incident"] = mark_by_key.get(issues.get(row["id"]))
            # Only counts and ticket IDs belong in a pinned group message.
            tickets = await conn.fetch(
                "SELECT id, COUNT(*) OVER() AS total "
                "FROM tickets WHERE status='open' ORDER BY created_at DESC, id DESC LIMIT 8"
            )
        return {
            "interval_seconds": await get_probe_interval(db),
            "routes": [{key: row.get(key) for key in (
                "id", "label", "server", "protocol", "state", "incident", "latency_ms", "age_seconds", "observed_at"
            )} for row in rows],
            "ticket_count": tickets[0]["total"] if tickets else 0,
            "tickets": [dict(ticket) for ticket in tickets],
        }

    @app.post(PATH + "/incident")
    async def incident(request: Request, body: IncidentUpdate):
        if not _internal_token_ok(request):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        if not any(row["id"] == body.target and row["state"] in {"error", "warning"} for row in _snapshot()):
            return JSONResponse({"error": "инцидент уже не активен"}, status_code=409)
        async with db.connect() as connection:
            if body.state == "open":
                await connection.execute("DELETE FROM runtime_settings WHERE setting_key=?", (_key(body.target),))
            else:
                await connection.execute(
                    "INSERT INTO runtime_settings (setting_key, setting_value) VALUES (?, ?) "
                    "ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value, updated_at=NOW()",
                    (_key(body.target), body.state),
                )
            await connection.commit()
        return {"ok": True}

    @app.post(PATH + "/interval")
    async def interval(request: Request, body: IntervalUpdate):
        if not _internal_token_ok(request):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        return {"seconds": await set_probe_interval(db, body.seconds)}
