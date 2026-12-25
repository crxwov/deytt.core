"""Owner-scoped customer grant of the bot's one-time default proxy plan."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import mtproxy
from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.mtproxy.plans import PROXY_GB
from app.routers._shared.operations import check_rate_limit

from .bot_api import _channel_gate_ok
from .common import _active_paid_subscription, _err
from .session import _fetch_user, _require_tg_id


logger = get_logger("tg-miniapp")


def register(router: APIRouter):
    @router.post("/api/tg/proxy/grant")
    async def tg_proxy_grant(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        if not check_rate_limit(f"tg:{tg_id}", "proxy_grant", limit=2, period=120):
            return _err(429, "rate_limited")
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")
        if not _active_paid_subscription(user):
            return _err(409, "proxy_grant_subscription_required")
        if not await _channel_gate_ok(tg_id):
            return _err(403, "channel_required", channel_url=settings.required_channel_url)
        try:
            # The shared helper enforces historical self-claim eligibility and
            # preserves traffic usage; request bodies cannot override entitlements.
            await mtproxy.issue_plan(
                db, tg_id=tg_id, quota_bytes=settings.mtproxy_plan_default_gb * PROXY_GB,
                months=1, note="self",
            )
            status = await mtproxy.plan_status(db, tg_id)
        except (ValueError, RuntimeError):
            return _err(409, "proxy_grant_unavailable")
        except Exception:
            logger.error("[TG] proxy self grant failed for %s", tg_id)
            return _err(502, "proxy_grant_unavailable")
        if status is None:
            return _err(502, "proxy_grant_unavailable")
        return JSONResponse({"ok": True, "proxy": status})
