"""Трафик пользователя для Telegram Mini App (GET /api/tg/traffic)."""

from __future__ import annotations

import calendar
from datetime import datetime, timezone
import math

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import awg_quota, mtproxy
from app.config import settings
from app.database import db
from app.personal_lte import LTE_MONTH_TIMEZONE, lte_monthly_limit, lte_monthly_usage

from .common import _err
from .session import _fetch_user, _require_tg_id


def register(router: APIRouter):
    @router.get("/api/tg/traffic")
    async def tg_traffic(r: Request):
        tg_id, error = await _require_tg_id(r)
        if error:
            return error
        user = await _fetch_user(tg_id)
        if user is None:
            return _err(404, "not_registered")
        if user.get("blocked_at") is not None:
            return _err(403, "blocked")

        proxy = await mtproxy.plan_status(db, tg_id)
        awg = await awg_quota.awg_plan_status(db, tg_id)

        sub_tariff = user.get("subscription_tariff_code")
        sub_expires = user.get("subscription_expires_at")
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        is_sub_active = bool(sub_tariff and (sub_expires is None or sub_expires > now))
        if is_sub_active:
            lte_limit = lte_monthly_limit(sub_tariff)
            lte_used = await lte_monthly_usage(tg_id)
            now_tz = datetime.now(LTE_MONTH_TIMEZONE)
            _, last_day = calendar.monthrange(now_tz.year, now_tz.month)
            end_of_month = now_tz.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)
            month_end_utc = end_of_month.astimezone(timezone.utc).replace(tzinfo=None)
            lte_expiry = min(sub_expires, month_end_utc) if sub_expires else month_end_utc

            if proxy is None:
                proxy = {
                    "plan_id": None,
                    "quota_bytes": lte_limit,
                    "used_bytes": lte_used,
                    "per_key_conns": settings.mtproxy_default_max_conns,
                    "expires_at": lte_expiry.isoformat(sep=" "),
                    "days_left": max(0, math.ceil((lte_expiry - now).total_seconds() / 86400)),
                    "keys": [],
                }
            else:
                proxy["quota_bytes"] = max(int(proxy.get("quota_bytes") or 0), lte_limit)
                proxy["used_bytes"] = lte_used
                proxy["expires_at"] = lte_expiry.isoformat(sep=" ")
                proxy["days_left"] = max(0, math.ceil((lte_expiry - now).total_seconds() / 86400))

        return JSONResponse({"proxy": proxy, "awg": awg})
