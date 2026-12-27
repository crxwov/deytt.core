# ruff: noqa: F401
"""Protocol management for VPN services (AmneziaWG, Hysteria2, Sing-box).

Handles config generation, peer management, profile caching,
and subscription generation for various VPN protocols.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import shlex
import subprocess
import time
import urllib.parse
import uuid
import zlib
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings
from app.edge_registry import happ_nodes as registered_happ_nodes
from app.awg_config import (
    STANDARD_AWG_ENDPOINT_HOST,
    STANDARD_AWG_INTERFACE,
    STANDARD_AWG_MTU,
    STANDARD_AWG_PARAMS,
    STANDARD_AWG_PARAMS_TEXT,
    STANDARD_AWG_PORT,
    STANDARD_AWG_RUNTIME_HEADERS,
    parse_awg_config,
    standard_awg_validation_errors,
)

logger = logging.getLogger(__name__)

# Physical-network probes: Chrome ClientHello stalls on some WS/TLS routes,
# while iOS completes with the same endpoint, SNI, credentials and CA checks.
WS_TLS_FINGERPRINT = "ios"
VLESS_TLS_FINGERPRINT = getattr(settings, "vless_tls_fingerprint", "firefox")

# Профили обхода по умолчанию (fallback если БД недоступна)
DEFAULT_HYSTERIA_PROFILES = [
    {
        "id": 1, "protocol": "hysteria2", "name": "apple_proxy",
        "display_name": "Avito Proxy", "port": 8443,
        "config_json": json.dumps({
            "masquerade_type": "proxy",
            "masquerade_url": "https://www.avito.ru",
            "obfs": "salamander",
            "sni": "deytt.space",
            "rewrite_host": True
        })
    },
]

DEFAULT_AWG_PROFILES = [
    {
        "id": 5, "protocol": "amneziawg", "name": "default",
        "display_name": "Стандартный", "port": 51820,
        "config_json": json.dumps({
            "awg_params": STANDARD_AWG_PARAMS_TEXT,
            "interface": "awg0",
            "subnet_base": "10.8.0."
        })
    },
]

# Маппинг порт → интерфейс для AWG профилей
AWG_PORT_TO_INTERFACE = {
    51820: {"interface": "awg0", "conf": "/etc/amnezia/amneziawg/awg0.conf", "subnet_base": "10.8.0."},
    51821: {"interface": "awg1", "conf": "/etc/amnezia/amneziawg/awg1.conf", "subnet_base": "10.8.1."},
    51822: {"interface": "awg2", "conf": "/etc/amnezia/amneziawg/awg2.conf", "subnet_base": "10.8.2."},
    51823: {"interface": "awg3", "conf": "/etc/amnezia/amneziawg/awg3.conf", "subnet_base": "10.8.3."},
}


def _traffic_bytes(value: str) -> int:
    """Convert the human-readable transfer value emitted by awg/wg to bytes.

    awg/wg печатают «245.33 MiB received, 10.13 GiB sent» — к числу приклеено
    слово направления, поэтому match (не fullmatch): иначе парсер возвращает 0
    и месячная квота AmneziaWG никогда не видит трафик (регресс 2026-09).
    """
    match = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?i?B|bytes?)", value, re.I)
    if not match:
        return 0
    amount = float(match.group(1))
    unit = match.group(2).lower()
    powers = {"b": 0, "byte": 0, "bytes": 0, "kib": 1, "mib": 2, "gib": 3, "tib": 4,
              "kb": 1, "mb": 2, "gb": 3, "tb": 4}
    base = 1024 if "i" in unit else 1000
    return max(0, int(amount * (base ** powers.get(unit, 0))))


def _format_bytes(value: int) -> str:
    value = max(0, int(value or 0))
    for unit, size in (("GiB", 1024 ** 3), ("MiB", 1024 ** 2), ("KiB", 1024)):
        if value >= size:
            return f"{value / size:.2f} {unit}"
    return f"{value} B"


XRAY_STATS_EMAIL_RE = re.compile(r"^tg-(\d+)(-trojan)?@deytt\.invalid$")
XRAY_STATS_SERVER = "127.0.0.1:10085"


def _parse_xray_stats(payload: str, source_id: str) -> Dict[int, Dict]:
    """Convert Xray's per-user counters to tracker observations."""
    try:
        data = json.loads(payload or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}

    result: Dict[int, Dict] = {}
    for stat in data.get("stat", []):
        name = str(stat.get("name", ""))
        parts = name.split(">>>")
        if len(parts) != 4 or parts[0] != "user" or parts[2] != "traffic":
            continue
        identity = XRAY_STATS_EMAIL_RE.fullmatch(parts[1])
        if not identity or parts[3] not in ("uplink", "downlink"):
            continue
        try:
            value = max(0, int(stat.get("value", 0) or 0))
        except (TypeError, ValueError):
            continue
        tg_id = int(identity.group(1))
        item = result.setdefault(tg_id, {"sources": {}})
        protocol_suffix = ":trojan" if identity.group(2) else ""
        source = item["sources"].setdefault(
            f"{source_id}{protocol_suffix}", {"rx_bytes": 0, "tx_bytes": 0}
        )
        source["tx_bytes" if parts[3] == "uplink" else "rx_bytes"] = value
    return result


def _endpoint_host(endpoint: str) -> str:
    endpoint = endpoint.strip()
    if endpoint.startswith("[") and "]" in endpoint:
        return endpoint[1:endpoint.index("]")]
    if endpoint.count(":") == 1:
        return endpoint.rsplit(":", 1)[0]
    return endpoint


def _without_peer_block(lines: List[str], pubkey: str) -> List[str]:
    """Вернуть AWG-конфиг без блока [Peer] с указанным публичным ключом."""
    result: List[str] = []
    index = 0

    while index < len(lines):
        if lines[index].strip() != "[Peer]":
            result.append(lines[index])
            index += 1
            continue

        block_end = index + 1
        while block_end < len(lines) and not lines[block_end].strip().startswith("["):
            block_end += 1
        block = lines[index:block_end]
        block_pubkey = next(
            (
                line.split("=", 1)[1].strip()
                for line in block
                if line.strip().startswith("PublicKey") and "=" in line
            ),
            None,
        )
        if block_pubkey != pubkey:
            result.extend(block)
        index = block_end

    return result

# Изолированный режим Amnezia: отдельный интерфейс awg2, пониженный MTU для обхода DPI
AMNEZIA_ISOLATED_PORT = 51822
AMNEZIA_ISOLATED_MTU = 1380


__all__ = [name for name in globals() if not name.startswith("__")]
