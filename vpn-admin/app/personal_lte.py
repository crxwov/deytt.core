from app.logging_config import get_logger
logger = get_logger('personal_lte')
"""Personal, manually selected CDN profile for one subscription."""

import base64
import json
import os
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlencode

from app.config import settings

LTE_PATH = os.getenv("LTE_PATH", "/assets/REPLACE_WITH_LTE_PATH/stream/")
LTE_HOST = "front.deytt.space"
LTE_MONTHLY_LIMIT_BYTES = 30_000_000_000
LTE_TRIAL_LIMIT_BYTES = 1_000_000_000
LTE_MONTH_TIMEZONE = ZoneInfo("Asia/Yekaterinburg")
LTE_EXTRA = {
    "uplinkHTTPMethod": "GET",
    "uplinkDataPlacement": "header",
    "uplinkDataKey": "data",
    "noSSEHeader": True,
    "scMaxEachPostBytes": 4096,
    "scMinPostsIntervalMs": 30,
    "serverMaxHeaderBytes": 32768,
}


def lte_month_period(now: datetime | None = None) -> str:
    current = now or datetime.now(LTE_MONTH_TIMEZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=LTE_MONTH_TIMEZONE)
    else:
        current = current.astimezone(LTE_MONTH_TIMEZONE)
    return current.strftime("%Y-%m")


def is_lte_owner(tg_id: int) -> bool:
    owner = os.environ.get("DEYTT_LTE_OWNER_TG_ID", "").strip()
    return bool(owner and owner.isdecimal() and owner == str(tg_id))


def lte_uri(token: str) -> str:
    client_id = lte_client_id(token)
    query = urlencode({
        "type": "xhttp", "security": "tls", "encryption": "none",
        "sni": LTE_HOST, "host": LTE_HOST, "alpn": "h2,http/1.1",
        "fp": "firefox", "path": LTE_PATH, "mode": "packet-up",
        "extra": json.dumps(LTE_EXTRA, separators=(",", ":")),
    })
    return f"vless://{client_id}@{LTE_HOST}:443?{query}#{quote('🇪🇺 lte • белые списки')}"


def lte_client_id(token: str) -> uuid.UUID:
    ns = (settings.vless_uuid_namespace or "").strip()
    if not ns:
        raise ValueError("vless_uuid_namespace is not configured")
    return uuid.uuid5(uuid.UUID(ns), token)


def lte_xray_metadata(token: str) -> str:
    if not (settings.vless_uuid_namespace or "").strip():
        return ""
    outbound = {
        "tag": "route:DE:LTE",
        "protocol": "vless",
        "settings": {"vnext": [{
            "address": LTE_HOST,
            "port": 443,
            "users": [{"id": str(lte_client_id(token)), "encryption": "none"}],
        }]},
        "streamSettings": {
            "network": "xhttp",
            "security": "tls",
            "tlsSettings": {
                "serverName": LTE_HOST,
                "alpn": ["h2", "http/1.1"],
                "fingerprint": "firefox",
            },
            "xhttpSettings": {
                "path": LTE_PATH,
                "mode": "packet-up",
                "extra": LTE_EXTRA,
            },
        },
    }
    payload = {"version": 1, "outbound": outbound}
    return base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode("ascii")


async def lte_monthly_usage(tg_id: int, *, conn=None) -> int:
    try:
        if conn is not None and hasattr(conn, "fetchval"):
            value = await conn.fetchval(
                "SELECT COALESCE(SUM(t.rx_month_bytes + t.tx_month_bytes), 0) "
                "FROM client_traffic_counters t JOIN clients c ON c.id=t.client_id "
                "WHERE c.tg_id=$1 AND c.is_active=1 AND t.source_id LIKE '%:lte' "
                "AND t.month_period=$2",
                tg_id,
                lte_month_period(),
            )
            return max(0, int(value or 0))
        if conn is not None and hasattr(conn, "execute"):
            cursor = conn.execute(
                "SELECT COALESCE(SUM(t.rx_month_bytes + t.tx_month_bytes), 0) "
                "FROM client_traffic_counters t JOIN clients c ON c.id=t.client_id "
                "WHERE c.tg_id=? AND c.is_active=1 AND t.source_id LIKE '%:lte' "
                "AND t.month_period=?",
                (tg_id, lte_month_period()),
            )
            row = cursor.fetchone()
            return max(0, int(row[0] or 0)) if row else 0
        from app.database import db
        async with db.connect() as d:
            row = await (await d.execute(
                "SELECT COALESCE(SUM(t.rx_month_bytes + t.tx_month_bytes), 0) "
                "FROM client_traffic_counters t JOIN clients c ON c.id=t.client_id "
                "WHERE c.tg_id=? AND c.is_active=1 AND t.source_id LIKE '%:lte' "
                "AND t.month_period=?",
                (tg_id, lte_month_period()),
            )).fetchone()
            return max(0, int(row[0] or 0)) if row else 0
    except Exception as exc:
        logger.warning("[LTE USAGE] Failed to fetch monthly usage: %s", exc)
        return 0


def lte_monthly_limit(access_type: str | None = None) -> int:
    """Вернуть месячный лимит LTE: 1 ГБ для trial, 30 ГБ для платных и реферальных."""
    if str(access_type or "").strip().lower() == "trial":
        return LTE_TRIAL_LIMIT_BYTES
    return LTE_MONTHLY_LIMIT_BYTES


def apply_lte_profile(
    tg_id: int,
    token: str,
    uris: list[str],
    *,
    monthly_usage_bytes: int = 0,
    access_type: str | None = None,
    limit_bytes: int | None = None,
) -> None:
    limit = limit_bytes if limit_bytes is not None else lte_monthly_limit(access_type)
    if monthly_usage_bytes >= limit:
        return
    if not (settings.vless_uuid_namespace or "").strip():
        return
    if not uris:
        raise ValueError("personal LTE requires the existing auto-pick profile")
    uris.insert(1, lte_uri(token))
