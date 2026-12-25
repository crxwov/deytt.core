"""Happ device metadata, usage and subscription response metadata."""

import base64
import re
import urllib.parse
from typing import Optional

from fastapi import Request

from app._protocols.subscriptions.routing import HAPP_PING_URL
from app.database import db
from app.logging_config import get_logger
from app.personal_lte import LTE_MONTHLY_LIMIT_BYTES
from app.tariff_catalog import tariff_name_for_devices
from app.usage_tracker import usage_tracker

logger = get_logger("routers")
HAPP_CHANNEL_URL = "https://t.me/deytt_u"
HAPP_UPDATE_INTERVAL = "1"
HAPP_REQUEST_TIMEOUT = "15"
HAPP_ANNOUNCEMENT = "@deytt_u"
# Задержка измеряется через прокси: только так Happ видит разницу между краем,
# где TCP-порт отвечает, и краем, где сессию добивает DPI после handshake.
# TCP-пинг такой край показывает зелёным, и выбор адреса/строки уходит в мёртвый узел.
HAPP_PING_TYPE = "proxy"
# A single probe avoids a second request for every route in a batch.
HAPP_PROXY_PING_MODE = "default"
HAPP_HWID_RE = re.compile(r"^[A-Za-z0-9=_{}:.-]{6,128}$")
def _happ_device_limit_uri() -> str:
    """Возвращает валидную, но заведомо недоступную запись для Happ."""
    label = urllib.parse.quote("⚠️ лимит устройств исчерпан", safe="")
    return f"hy2://device-limit@0.0.0.0:1?sni=disabled.invalid#{label}"


def _happ_blocked_device_uri() -> str:
    """Возвращает распознаваемую Happ-запись без рабочего доступа."""
    label = urllib.parse.quote("устройство заблокировано", safe="")
    return f"hy2://device-disabled@0.0.0.0:1?sni=disabled.invalid#{label}"


def _clean_happ_device_header(value: str, limit: int) -> str:
    """Нормализует недоверенные метаданные устройства из HTTP-заголовка."""
    return " ".join((value or "").split())[:limit]


def _extract_happ_device_headers(r: Request) -> Optional[dict[str, str]]:
    """Извлекает стандартные заголовки устройства, которые отправляет happ."""
    query_hwid = ""
    try:
        query_hwid = r.query_params.get("hwid") or ""
    except Exception:
        pass
    raw_hwid = r.headers.get("x-hwid") or r.headers.get("hwid") or query_hwid
    hwid = _clean_happ_device_header(raw_hwid.strip("{}"), 128)
    if not HAPP_HWID_RE.fullmatch(hwid):
        return None
    return {
        "hwid": hwid,
        "device_os": _clean_happ_device_header(r.headers.get("x-device-os") or r.headers.get("device-os") or "", 64),
        "os_version": _clean_happ_device_header(r.headers.get("x-ver-os") or r.headers.get("ver-os") or "", 64),
        "device_model": _clean_happ_device_header(r.headers.get("x-device-model") or r.headers.get("device-model") or "", 160),
        "user_agent": _clean_happ_device_header(r.headers.get("user-agent", ""), 255),
    }


async def _record_happ_device(d, tg_id: int, r: Request) -> bool:
    """Создаёт или обновляет устройство по стабильному HWID из запроса подписки."""
    device = _extract_happ_device_headers(r)
    if device is None:
        return False
    device_model = device["device_model"]
    is_connect = (
        r.headers.get("x-deytt-client", "").strip().lower() == "deytt-connect"
        or "deytt-connect" in device["user_agent"].lower()
    )
    if not device_model and is_connect:
        device_model = f"deytt./connect ({device['device_os']})" if device["device_os"] else "deytt./connect"
    try:
        await d.execute(
            """
            INSERT INTO happ_devices (
                tg_id, hwid, device_os, os_version, device_model, user_agent,
                first_seen, last_seen
            ) VALUES (?, ?, ?, ?, ?, ?, NOW(), NOW())
            ON CONFLICT (tg_id, hwid) DO UPDATE SET
                device_os=COALESCE(NULLIF(EXCLUDED.device_os, ''), happ_devices.device_os),
                os_version=COALESCE(NULLIF(EXCLUDED.os_version, ''), happ_devices.os_version),
                device_model=COALESCE(NULLIF(EXCLUDED.device_model, ''), happ_devices.device_model),
                user_agent=COALESCE(NULLIF(EXCLUDED.user_agent, ''), happ_devices.user_agent),
                last_seen=NOW()
            """,
            (
                tg_id,
                device["hwid"],
                device["device_os"],
                device["os_version"],
                device_model,
                device["user_agent"],
            ),
        )
        return True
    except Exception as exc:
        # Метаданные устройства не должны делать подписку недоступной.
        logger.warning("[HAPP DEVICE] Could not save metadata for tg_id=%s: %s", tg_id, exc)
        return False


async def _happ_device_is_blocked(d, tg_id: int, r: Request) -> bool:
    """Check a durable HWID denial before serving any subscription credentials."""
    device = _extract_happ_device_headers(r)
    if device is None:
        return False
    row = await (await d.execute(
        "SELECT blocked_at FROM happ_devices WHERE tg_id=? AND hwid=? LIMIT 1",
        (tg_id, device["hwid"]),
    )).fetchone()
    return bool(row and row[0] is not None)


async def _happ_device_is_allowed(
    d, tg_id: int, r: Request, device_limit: Optional[int]
) -> bool:
    """Разрешает известные устройства и ограничивает новые устройства."""
    if device_limit is None:
        return True
    device = _extract_happ_device_headers(r)
    try:
        await d.execute("SELECT tg_id FROM tg_users WHERE tg_id=? FOR UPDATE", (tg_id,))
        if device is None:
            count = await (await d.execute(
                "SELECT COUNT(*) FROM happ_devices WHERE tg_id=? AND blocked_at IS NULL", (tg_id,)
            )).fetchone()
            return int(count[0] or 0) < max(1, int(device_limit))
        known = await (await d.execute(
            "SELECT id, blocked_at FROM happ_devices WHERE tg_id=? AND hwid=? LIMIT 1",
            (tg_id, device["hwid"]),
        )).fetchone()
        if known:
            if known[1] is not None:
                return False
            position = await (await d.execute(
                "SELECT COUNT(*) FROM happ_devices WHERE tg_id=? AND blocked_at IS NULL AND id<=?",
                (tg_id, known[0]),
            )).fetchone()
            return int(position[0] or 0) <= max(1, int(device_limit))
        count = await (await d.execute(
            "SELECT COUNT(*) FROM happ_devices WHERE tg_id=? AND blocked_at IS NULL", (tg_id,)
        )).fetchone()
        return int(count[0] or 0) < max(1, int(device_limit))
    except Exception as exc:
        logger.warning("[HAPP DEVICE] Could not check limit for tg_id=%s: %s", tg_id, exc)
        return True


def _happ_userinfo(
    expire_ts: Optional[int],
    *,
    upload: int = 0,
    download: int = 0,
    total: int = 0,
) -> str:
    """Метаданные Happ: total=0 — безлимит, expire отсутствует у бессрочных."""
    fields = [f"upload={upload}", f"download={download}", f"total={total}"]
    if expire_ts is not None:
        fields.append(f"expire={expire_ts}")
    return "; ".join(fields)


async def _happ_userinfo_for_clients(
    expire_ts: Optional[int],
    client_db_ids: set[int],
    *,
    conn=None,
) -> str:
    """Возвращает сохранённый трафик, не задерживая HTTP-ответ live-опросом."""
    if not client_db_ids:
        return _happ_userinfo(expire_ts)

    try:
        if conn is not None:
            # Endpoint уже держит соединение из пула. Повторный acquire здесь
            # создаёт pool starvation: при N одновременных запросах все N
            # соединений заняты внешним контекстом и каждый ждёт ещё одно.
            rows = await conn.fetch(
                """SELECT client_id,
                          COALESCE(SUM(rx_total_bytes), 0) AS rx_bytes,
                          COALESCE(SUM(tx_total_bytes), 0) AS tx_bytes
                   FROM client_traffic_counters
                   WHERE client_id = ANY($1::bigint[])
                   GROUP BY client_id""",
                sorted(client_db_ids),
            )
            upload = sum(int(row["tx_bytes"] or 0) for row in rows)
            download = sum(int(row["rx_bytes"] or 0) for row in rows)
        else:
            # Фоновый UsageTracker обновляет эти значения отдельно от запроса.
            stats = await usage_tracker.totals()
            upload = sum(
                int(item.get("tx_bytes", 0) or 0)
                for client_id, item in stats.items()
                if client_id in client_db_ids
            )
            download = sum(
                int(item.get("rx_bytes", 0) or 0)
                for client_id, item in stats.items()
                if client_id in client_db_ids
            )
        return _happ_userinfo(expire_ts, upload=upload, download=download, total=0)
    except Exception as exc:
        logger.warning("[HAPP USAGE] Failed to calculate usage: %s", exc)
        return _happ_userinfo(expire_ts)


async def _active_server_host_for_connection(connection) -> Optional[str]:
    """Read the control-plane host without acquiring a nested pool connection."""
    if connection is None:
        return await db.get_active_server_host()
    try:
        row = await connection.fetchrow(
            "SELECT host FROM servers "
            "WHERE is_active = TRUE AND role = 'control-plane' LIMIT 1"
        )
        return row["host"] if row else None
    except Exception as exc:
        logger.warning("[HAPP] Failed to read active server host: %s", exc)
        return None


def _happ_subscription_announcement(
    tariff_code: Optional[str], device_count: int, device_limit: Optional[int],
    *, cdn_usage_bytes: Optional[int] = None,
    cdn_limit_bytes: Optional[int] = None,
) -> str:
    """Показывает тариф, устройства и личный месячный счётчик LTE."""
    code = str(tariff_code or "").strip().lower()
    if code == "trial":
        label = "подписка"
    elif device_limit == 0:
        label = "deytt./mt"
    elif device_limit is None:
        label = "deytt./ultra"
    else:
        label = tariff_name_for_devices(max(1, int(device_limit)))
    count = max(0, int(device_count or 0))
    limit = (
        "∞" if device_limit is None else
        "0" if int(device_limit) == 0 else str(max(1, int(device_limit)))
    )
    announcement = f"{label} • устройства {count}/{limit}"
    if cdn_usage_bytes is not None:
        policy_bytes = cdn_limit_bytes if cdn_limit_bytes is not None else LTE_MONTHLY_LIMIT_BYTES
        used_gb = max(0, int(cdn_usage_bytes)) / 1_000_000_000
        policy_gb = policy_bytes / 1_000_000_000
        if cdn_usage_bytes >= policy_bytes:
            announcement += (
                f"\nбелые списки LTE: {used_gb:.2f}/{policy_gb:.0f} ГБ в месяц"
                " · лимит исчерпан"
            )
        else:
            announcement += (
                f"\nбелые списки LTE: {used_gb:.2f}/{policy_gb:.0f} ГБ в месяц"
            )
    return announcement


def _happ_profile_title(user_label: str) -> str:
    """Название бренда и username в пределах лимита Happ (25 символов)."""
    return f"deytt. • {user_label}"[:25].rstrip()


def sanitize_header(value):
    """Sanitize HTTP header value to ASCII-only, strip trailing spaces."""
    if value is None:
        return ""
    return str(value).encode('ascii', 'ignore').decode('ascii').strip()


def _happ_headers(
    title: str,
    userinfo: str,
    routing: str = "",
    announcement: str = HAPP_ANNOUNCEMENT,
) -> dict:
    """Единые метаданные для всех форматов Happ-подписки."""
    announcement_b64 = base64.b64encode(announcement.encode("utf-8")).decode("ascii")
    headers = {
        "Content-Disposition": "inline; filename=subscription",
        "Cache-Control": "no-cache, no-store",
        "Profile-Title": sanitize_header(title),
        "Profile-Update-Interval": HAPP_UPDATE_INTERVAL,
        "Subscription-Request-Timeout": HAPP_REQUEST_TIMEOUT,
        "Subscription-Userinfo": sanitize_header(userinfo),
        "Support-Url": HAPP_CHANNEL_URL,
        "Profile-Web-Page-Url": HAPP_CHANNEL_URL,
        "Announce": f"base64:{announcement_b64}",
        "hide-settings": "1",
        "manual-block-user-agent": "true",
        "xray-tun-enable": "true",
        "routing-enable": "true",
        "subscription-autoconnect": "1",
        "subscription-autoconnect-type": "lowestdelay",
        "subscription-ping-onopen-enabled": "1",
        "subscription-auto-update-open-enable": "0",
        "subscription-always-hwid-enable": "1",
        "subscription-alternative-hwid-enabled": "true",
        # Happ documents a separate XHTTP memory mode intended to improve
        # stability/performance. Only the XHTTP-specific switch is enabled.
        "no-limit-xhttp-enabled": "1",
        # Обоснование выбора значений — у констант HAPP_PING_TYPE / HAPP_PING_URL.
        "ping-type": HAPP_PING_TYPE,
        "check-url-via-proxy": HAPP_PING_URL,
        "proxy-ping-mode": HAPP_PROXY_PING_MODE,
        "proxy-ping-timeout": "10",
        # auto.deytt.space has several Xray edges. Happ must resolve and probe
        # every address before connecting instead of reusing an arbitrary DNS answer.
        # В РФ Cloudflare DoH (1.1.1.1) блокируется ТСПУ, поэтому используется стабильный Yandex DoH.
        "server-address-resolve-enable": "1",
        "server-address-resolve-dns-domain": "https://common.dot.dns.yandex.net/dns-query",
        "server-address-resolve-dns-ip": "77.88.8.8",
    }
    if routing:
        headers["routing"] = sanitize_header(routing)
    return headers


def _clash_headers(
    title: str,
    userinfo: str,
    announcement: str = HAPP_ANNOUNCEMENT,
) -> dict:
    """HTTP response metadata for FlClash / FlClashX / Mihomo subscriptions."""
    title_b64 = base64.b64encode((title or "deytt.").encode("utf-8")).decode("ascii")
    announcement_b64 = base64.b64encode((announcement or HAPP_ANNOUNCEMENT).encode("utf-8")).decode("ascii")
    return {
        "Content-Disposition": 'attachment; filename="deytt.yaml"',
        "Cache-Control": "no-cache, no-store",
        "Profile-Title": f"base64:{title_b64}",
        "Profile-Update-Interval": HAPP_UPDATE_INTERVAL,
        "Subscription-Userinfo": sanitize_header(userinfo),
        "Support-Url": HAPP_CHANNEL_URL,
        "Profile-Web-Page-Url": HAPP_CHANNEL_URL,
        "Announce": f"base64:{announcement_b64}",
    }


def _happ_body_preamble(
    title: str,
    userinfo: str,
    announcement: str = HAPP_ANNOUNCEMENT,
) -> list[str]:
    """Метаданные в теле нужны клиентам, которые игнорируют HTTP-заголовки."""
    announcement_b64 = base64.b64encode(announcement.encode("utf-8")).decode("ascii")
    return [
        f"#profile-title: {title}",
        f"#subscription-userinfo: {userinfo}",
        f"#support-url: {HAPP_CHANNEL_URL}",
        f"#profile-web-page-url: {HAPP_CHANNEL_URL}",
        f"#announce: base64:{announcement_b64}",
        f"#profile-update-interval: {HAPP_UPDATE_INTERVAL}",
        f"#subscription-request-timeout: {HAPP_REQUEST_TIMEOUT}",
        "#hide-settings: 1",
        "#manual-block-user-agent: true",
        "#xray-tun-enable: true",
        "#routing-enable: true",
        "#subscription-autoconnect: 1",
        "#subscription-autoconnect-type: lowestdelay",
        "#subscription-ping-onopen-enabled: 1",
        "#subscription-auto-update-open-enable: 0",
        "#subscription-always-hwid-enable: 1",
        "#subscription-alternative-hwid-enabled: true",
        "#no-limit-xhttp-enabled: 1",
        f"#ping-type: {HAPP_PING_TYPE}",
        f"#check-url-via-proxy: {HAPP_PING_URL}",
        f"#proxy-ping-mode: {HAPP_PROXY_PING_MODE}",
        "#proxy-ping-timeout: 10",
        "#server-address-resolve-enable: 1",
        "#server-address-resolve-dns-domain: https://common.dot.dns.yandex.net/dns-query",
        "#server-address-resolve-dns-ip: 77.88.8.8",
        "",
    ]
