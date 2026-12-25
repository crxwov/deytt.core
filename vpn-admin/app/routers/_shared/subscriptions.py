"""Subscription URL, access and client-import helpers."""

import json
import os
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Optional

from fastapi import Request

from app.config import settings
from app.database import db
from app.logging_config import get_logger
from app.awg_config import (
    AWG_RELAY_PORTS,
    STANDARD_AWG_PORT,
    awg15_validation_errors,
    awg31_validation_errors,
)

logger = get_logger("routers")


def _amnezia_catalog_endpoints(version: str) -> set[tuple[str, int]]:
    """Return (host, port) pairs from the explicit catalog for one Amnezia generation."""
    setting_name = "awg31_servers_json" if version == "31" else "awg15_servers_json"
    try:
        raw = json.loads(getattr(settings, setting_name, "[]") or "[]")
    except (TypeError, json.JSONDecodeError):
        return set()
    if not isinstance(raw, list):
        return set()
    endpoints = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        host = str(item.get("host") or "").strip().lower()
        try:
            port = int(item.get("port"))
        except (TypeError, ValueError):
            continue
        if host and 1 <= port <= 65535:
            endpoints.add((host, port))
    return endpoints


def _subscription_url_for_request(r: Request, token: str, fmt: str = "hysteria") -> str:
    """Собирает абсолютный Happ URL на стабильном IPv4-only домене."""
    base_url = str(r.url_for("subscription_by_token", token=token))
    parts = urllib.parse.urlsplit(base_url)
    stable_host = (
        getattr(settings, "happ_subscription_host", "").strip()
        or getattr(settings, "happ_auto_pick_host", "").strip()
    )
    if stable_host:
        base_url = urllib.parse.urlunsplit(parts._replace(
            scheme="https", netloc=stable_host,
        ))
    if not fmt:
        return base_url
    return f"{base_url}?format={urllib.parse.quote(fmt, safe='')}"


async def _load_amnezia_config(token: str, version: str = "31") -> dict:
    """Возвращает последний валидный AWG-конфиг выбранного поколения."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token or ""):
        return {"status": "invalid"}
    client_type = "wireguard31" if version == "31" else "wireguard"
    if version == "31" and not settings.awg31_beta_enabled:
        return {"status": "unavailable"}

    async with db.connect() as d:
        rows = await (await d.execute(
            """
            SELECT u.access_type, u.blocked_at, u.subscription_expires_at,
                   c.config, c.name, c.client_pubkey
            FROM tg_users u
              LEFT JOIN clients c
              ON c.tg_id=u.tg_id AND c.type=? AND c.is_active=1
            WHERE u.sub_token=?
            ORDER BY c.id DESC
            """,
            (client_type, token),
        )).fetchall()

    if not rows:
        return {"status": "invalid"}
    if not _subscription_is_active(rows[0][0], rows[0][1], rows[0][2]):
        return {"status": "expired"}
    has_config = False
    configs = []
    seen_endpoints = set()
    catalog_endpoints = _amnezia_catalog_endpoints(version)
    for row in rows:
        if not row[3]:
            continue
        has_config = True
        try:
            config_text = str(row[3])
            legacy_it_ip = os.getenv("LEGACY_IT_IP", "").strip()
            legacy_de_ips = [x.strip() for x in os.getenv("LEGACY_DE_IPS", "").split(",") if x.strip()]
            legacy_fi_ips = [x.strip() for x in os.getenv("LEGACY_FI_IPS", "").split(",") if x.strip()]
            target_port = "51829" if version == "31" else "51828"
            src_port = "51825" if version == "31" else "51824"
            # Rewrite legacy direct Italy endpoints to cascade endpoints
            if "it.deytt.space" in config_text or (legacy_it_ip and legacy_it_ip in config_text):
                config_text = config_text.replace(f"it.deytt.space:{src_port}", f"tr-it.deytt.space:{target_port}")
                if legacy_it_ip:
                    config_text = config_text.replace(f"{legacy_it_ip}:{src_port}", f"tr-it.deytt.space:{target_port}")
            # Keep Germany AWG direct on de.deytt.space (also normalize legacy RU cascade or raw DE IPs)
            ru_de_port = "51831" if version == "31" else "51830"
            if f"ru.deytt.space:{ru_de_port}" in config_text or any(ip in config_text for ip in legacy_de_ips):
                config_text = config_text.replace(f"ru.deytt.space:{ru_de_port}", f"de.deytt.space:{src_port}")
                for ip in legacy_de_ips:
                    config_text = config_text.replace(f"{ip}:{src_port}", f"de.deytt.space:{src_port}")
            # Keep Finland AWG direct on fl.deytt.space (also normalize legacy RU cascade or raw FI IPs)
            ru_fi_port = "51833" if version == "31" else "51832"
            if f"ru.deytt.space:{ru_fi_port}" in config_text or any(ip in config_text for ip in legacy_fi_ips):
                config_text = config_text.replace(f"ru.deytt.space:{ru_fi_port}", f"fl.deytt.space:{src_port}")
                for ip in legacy_fi_ips:
                    config_text = config_text.replace(f"{ip}:{src_port}", f"fl.deytt.space:{src_port}")
            if version == "31":
                errors = awg31_validation_errors(config_text)
                if errors:
                    raise ValueError(f"AWG 3.1 config validation failed: {', '.join(errors)}")
            else:
                errors = awg15_validation_errors(config_text)
                if errors:
                    raise ValueError(f"AWG 1.5 config validation failed: {', '.join(errors)}")
        except Exception as exc:
            logger.error("[AMNEZIA] Refusing invalid AWG config candidate: %s", exc)
            continue
        host = _amnezia_server_host(config_text)
        port = _amnezia_endpoint_port(config_text)
        endpoint = (host.lower(), port)
        if version in ("15", "31") and catalog_endpoints and endpoint not in catalog_endpoints:
            # Legacy 2.0 records remain a read-only compatibility path under
            # version=2; 1.5 and 3.1 subscriptions expose only their explicit catalog.
            continue
        if endpoint in seen_endpoints:
            continue
        seen_endpoints.add(endpoint)
        configs.append({
            "config": config_text,
            "name": str(row[4] or host or "deytt-amnezia"),
            "host": host,
            "port": port,
        })

    if not configs:
        return {"status": "unavailable" if has_config else "missing"}
    # Keep server indexes stable across the bot menu and the web import page.
    configs.sort(key=lambda item: (int(item.get("port") or 0), str(item.get("host") or "").lower()))
    # Keep ordering and provisioning identities, rewrite only the published endpoints.
    for item in configs:
        origin = (item["host"].lower(), item["port"])
        if origin in AWG_RELAY_PORTS:
            port = AWG_RELAY_PORTS[origin]
            item["config"] = item["config"].replace(f"{item['host']}:{item['port']}", f"ru.deytt.space:{port}")
            item.update(host="ru.deytt.space", port=port)
    first = configs[0]
    return {
        "status": "ready",
        "version": version,
        "config": first["config"],
        "name": first["name"],
        "port": first["port"],
        "configs": configs,
    }


def _amnezia_endpoint_port(config_text: str, fallback: int = 51820) -> int:
    """Extract a valid UDP endpoint port from a stored AWG config."""
    for source_line in config_text.splitlines():
        line = source_line.strip()
        if not line.lower().startswith("endpoint") or "=" not in line:
            continue
        endpoint = line.split("=", 1)[1].strip()
        try:
            port = int(endpoint.rsplit(":", 1)[1])
        except (IndexError, ValueError):
            break
        if 1 <= port <= 65535:
            return port
        break
    return fallback


def _amnezia_server_host(config_text: str) -> str:
    """Берёт endpoint из самого конфига; URL сервера остаётся только fallback."""
    for source_line in config_text.splitlines():
        line = source_line.strip()
        if line.lower().startswith("endpoint") and "=" in line:
            endpoint = line.split("=", 1)[1].strip()
            if endpoint.startswith("[") and "]" in endpoint:
                return endpoint[1:endpoint.index("]")]
            if ":" in endpoint:
                return endpoint.rsplit(":", 1)[0]
            if endpoint:
                return endpoint

    configured = urllib.parse.urlsplit(settings.server_url)
    return configured.hostname or settings.server_url.replace("https://", "").replace("http://", "")


_VPN_CLIENT_UA_TOKENS = (
    "happ",
    "deytt-connect",
    "sing-box",
    "singbox",
    "hiddify",
    "v2rayn",
    "v2rayng",
    "nekobox",
    "nekoray",
    "clash",
    "mihomo",
    "flclash",
    "shadowrocket",
    "streisand",
    "karing",
    "loon",
    "surge",
    "quantumult",
    "stash",
    "sfi/",
    "sfa/",
    "sfm/",
    "sft/",
)


_CLASH_CLIENT_UA_TOKENS = ("flclash", "clash", "mihomo", "stash")


def _is_clash_subscription_client(r: Request) -> bool:
    """Detect FlClash / FlClashX / Mihomo / Clash-compatible clients."""
    user_agent = r.headers.get("user-agent", "").lower()
    return any(token in user_agent for token in _CLASH_CLIENT_UA_TOKENS)


def _has_explicit_vpn_client_signal(r: Request) -> bool:
    """Detect Happ, deytt./connect, or another VPN client by headers."""
    user_agent = r.headers.get("user-agent", "").lower()
    if any(token in user_agent for token in _VPN_CLIENT_UA_TOKENS):
        return True
    if r.headers.get("x-deytt-client", "").strip().lower() == "deytt-connect":
        return True
    if r.headers.get("x-hwid") or r.headers.get("hwid"):
        return True
    return False


def _is_vpn_subscription_client(r: Request) -> bool:
    """Allow subscription payload only for VPN clients or local deploy checks."""
    if _has_explicit_vpn_client_signal(r):
        return True
    client_host = r.client.host if r.client else ""
    host_header = r.headers.get("host", "").split(":", 1)[0].strip().lower()
    return (
        client_host in ("127.0.0.1", "::1")
        and host_header in ("localhost", "127.0.0.1", "[::1]", "::1")
        and not r.headers.get("x-forwarded-for")
        and not r.headers.get("x-real-ip")
    )


def _is_browser_request(r: Request) -> bool:
    """Отличает страницу установки от фонового запроса VPN-клиента."""
    if _has_explicit_vpn_client_signal(r):
        return False
    accept = r.headers.get("accept", "").lower()
    user_agent = r.headers.get("user-agent", "").lower()
    sec_fetch_dest = r.headers.get("sec-fetch-dest", "").lower()
    return "text/html" in accept or sec_fetch_dest == "document" or "mozilla/" in user_agent


async def _create_happ_deep_link(subscription_url: str) -> str:
    """Формирует прямой happ://add/ deep link без стороннего шифрования."""
    cleaned_url = (subscription_url or "").strip()
    if not cleaned_url:
        return ""
    return f"happ://add/{cleaned_url}"


def _subscription_expire_ts(expires_at: Optional[datetime]) -> Optional[int]:
    """Преобразует серверный TIMESTAMP в Unix time; None означает бессрочный доступ."""
    if expires_at is None:
        return None
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return int(expires_at.timestamp())


def _subscription_is_active(access_type: str, blocked_at, expires_at: Optional[datetime]) -> bool:
    """Единое правило доступа для выдачи подписки и Hysteria HTTP-auth."""
    if blocked_at is not None or access_type not in ("trial", "premium"):
        return False
    if expires_at is None:
        return True
    now = datetime.now(expires_at.tzinfo) if expires_at.tzinfo else datetime.utcnow()
    return expires_at > now
