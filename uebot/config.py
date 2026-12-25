# -*- coding: utf-8 -*-
"""Конфигурация Telegram-бота deytt.vpn"""

import json
import os
import re
from urllib.parse import quote_plus

from dotenv import load_dotenv

from awg_config import STANDARD_AWG_ENDPOINT_HOST, STANDARD_AWG_INTERFACE, STANDARD_AWG_PORT
from tariff_catalog import (
    CUSTOM_DEVICE_PRICES,
    PRESET_TARIFFS,
)

load_dotenv()

# ============ TELEGRAM ============
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_TG_ID = int(os.getenv("ADMIN_TG_ID", "0"))
SUPPORT_GROUP_ID = int(os.getenv("SUPPORT_GROUP_ID", "0"))

# ============ DATABASE ============
PG_USER = os.getenv("PG_USER", "vpn_saas")
PG_PASS = os.getenv("PG_PASS", "")
PG_HOST = os.getenv("PG_HOST", "127.0.0.1")
PG_PORT = int(os.getenv("PG_PORT", "5432"))
PG_DB = os.getenv("PG_DB", "vpn_db")
DB_POOL_MIN_SIZE = max(1, int(os.getenv("DB_POOL_MIN_SIZE", "2")))
DB_POOL_MAX_SIZE = max(DB_POOL_MIN_SIZE, int(os.getenv("DB_POOL_MAX_SIZE", "20")))

# DSN для asyncpg
DATABASE_DSN = (
    f"postgresql://{quote_plus(PG_USER)}:{quote_plus(PG_PASS)}"
    f"@{PG_HOST}:{PG_PORT}/{PG_DB}"
)

# ============ VPN SERVER ============
SERVER_URL = os.getenv("SERVER_URL", "https://deyttrealy.duckdns.org")
HAPP_SUBSCRIPTION_HOST = os.getenv(
    "HAPP_SUBSCRIPTION_HOST", "deytt.space"
).strip()
# Чистый IP/hostname без протокола и пути (для генерации vpn:// ключей)
SERVER_IP = SERVER_URL.replace("https://", "").replace("http://", "").split("/")[0].split(":")[0]

# ============ AMNEZIA WG ============
AWG_PATH = os.getenv("AWG_PATH", "/usr/bin/awg")
AWG31_PORT = int(os.getenv("AWG31_PORT", "51823"))
AWG31_BETA_ENABLED = os.getenv("AWG31_BETA_ENABLED", "1").strip().lower() in {
    "1", "true", "yes", "on",
}
AWG31_SERVER_CONFIG = os.getenv(
    "AWG31_SERVER_CONFIG", "/etc/amnezia/amneziawg/awg3.conf"
)
def _load_awg_server_catalog(env_key: str, default_servers: list[dict]) -> tuple[list[dict], dict[int, str]]:
    """Load only explicitly provisioned AWG contours from one JSON catalog."""
    raw = os.getenv(env_key, "").strip()
    try:
        servers = json.loads(raw) if raw else default_servers
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{env_key} must be a JSON array") from exc
    if not isinstance(servers, list) or not servers:
        raise RuntimeError(f"{env_key} must contain at least one server")

    normalized = []
    endpoints = {}
    endpoint_keys = set()
    for server in servers:
        if not isinstance(server, dict):
            raise RuntimeError(f"each {env_key} entry must be a JSON object")
        server_id = str(server.get("id") or "").strip().lower()
        host = str(server.get("host") or "").strip()
        interface = str(server.get("interface") or "").strip()
        conf = str(server.get("conf") or "").strip()
        short_label = str(server.get("short_label") or server_id).strip().upper()
        label = str(server.get("label") or server_id).strip()
        try:
            port = int(server.get("port"))
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"{env_key} server port must be an integer") from exc
        subnet_base = str(server.get("subnet_base") or "").strip()
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", server_id)
            or not host or not interface or not conf
            or not subnet_base or not 1 <= port <= 65535
        ):
            raise RuntimeError(f"{env_key} server entry is incomplete")
        endpoint_key = (host.lower(), port)
        if endpoint_key in endpoint_keys:
            raise RuntimeError(f"duplicate {env_key} server endpoint: {host}:{port}")
        endpoint_keys.add(endpoint_key)
        normalized_server = {
            "id": server_id,
            "short_label": short_label,
            "label": label,
            "host": host,
            "port": port,
            "interface": interface,
            "conf": conf,
            "subnet_base": subnet_base,
        }
        remote_fields = {
            "ssh_host": str(server.get("ssh_host") or "").strip(),
            "ssh_user": str(server.get("ssh_user") or "root").strip(),
            "ssh_key": str(server.get("ssh_key") or "").strip(),
            "known_hosts": str(server.get("known_hosts") or "").strip(),
        }
        has_remote_settings = any(
            server.get(name) not in (None, "")
            for name in ("ssh_host", "ssh_port", "ssh_key", "known_hosts")
        )
        if has_remote_settings:
            if not remote_fields["ssh_host"] or not remote_fields["ssh_key"] or not remote_fields["known_hosts"]:
                raise RuntimeError(f"{env_key} remote server SSH settings are incomplete")
            try:
                remote_fields["ssh_port"] = int(server.get("ssh_port") or 22)
            except (TypeError, ValueError) as exc:
                raise RuntimeError(f"{env_key} server SSH port must be an integer") from exc
            if not 1 <= remote_fields["ssh_port"] <= 65535 or not remote_fields["ssh_user"]:
                raise RuntimeError(f"{env_key} server SSH settings are invalid")
            normalized_server.update(remote_fields)
        normalized.append(normalized_server)
        endpoints.setdefault(port, f"{host}:{port}")
    return normalized, endpoints


_AWG15_DEFAULT_SERVERS = [{
    "id": "nl",
    "short_label": "NL",
    "label": "Нидерланды",
    "host": STANDARD_AWG_ENDPOINT_HOST,
    "port": STANDARD_AWG_PORT,
    "interface": STANDARD_AWG_INTERFACE,
    "conf": "/etc/amnezia/amneziawg/awg0.conf",
    "subnet_base": "10.8.0.",
}]
_AWG31_DEFAULT_SERVERS = [{
    "id": "nl",
    "short_label": "NL",
    "label": "Нидерланды",
    "host": "awg.deytt.space",
    "port": AWG31_PORT,
    "interface": "awg3",
    "conf": AWG31_SERVER_CONFIG,
    "subnet_base": "10.8.3.",
}]
AWG15_SERVERS, AWG15_SERVER_ENDPOINTS = _load_awg_server_catalog(
    "AWG15_SERVERS_JSON", _AWG15_DEFAULT_SERVERS
)
AWG31_SERVERS, AWG31_SERVER_ENDPOINTS = _load_awg_server_catalog(
    "AWG31_SERVERS_JSON", _AWG31_DEFAULT_SERVERS
)
AWG15_PORTS = {int(server["port"]) for server in AWG15_SERVERS}
AWG31_PORTS = {int(server["port"]) for server in AWG31_SERVERS}
# JSON map: host or host:port -> user-facing Amnezia server label.
_awg_default_labels = {
    f"{server['host']}:{server['port']}": server["label"]
    for server in (*AWG15_SERVERS, *AWG31_SERVERS)
}
AWG_SERVER_LABELS_JSON = os.getenv(
    "AWG_SERVER_LABELS_JSON",
    json.dumps(_awg_default_labels, ensure_ascii=False),
)
AWG_INTERFACES = {
    int(server["port"]): {
        "interface": server["interface"],
        "conf": server["conf"],
        "subnet_base": server["subnet_base"],
    }
    for server in AWG15_SERVERS
    if not server.get("ssh_key")
}
# Retained only for revoking old records; never used for new issuance.
AWG_LEGACY_INTERFACES = {
    51821: {"interface": "awg1", "conf": "/etc/amnezia/amneziawg/awg1.conf", "subnet_base": "10.8.1."},
    51822: {"interface": "awg2", "conf": "/etc/amnezia/amneziawg/awg2.conf", "subnet_base": "10.8.2."},
}
if AWG31_BETA_ENABLED:
    for _server in AWG31_SERVERS:
        if _server.get("ssh_key"):
            continue
        AWG_INTERFACES[int(_server["port"])] = {
            "interface": _server["interface"],
            "conf": _server["conf"],
            "subnet_base": _server["subnet_base"],
        }

# ============ HYSTERIA2 ============
HYSTERIA_CERT = os.getenv("HYSTERIA_CERT", "/etc/hysteria/ca.crt")
OPENSSL_PATH = os.getenv("OPENSSL_PATH", "/usr/bin/openssl")

# ============ RATE LIMIT ============
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "20"))

# ============ WEB CABINET (Mini App) ============
# Общий секрет для loopback-вызовов vpn-admin → callback-сервер бота
# (создание Platega-платежей из кабинета). Пусто = эндпоинт отключён.
MINIAPP_INTERNAL_TOKEN = os.getenv("MINIAPP_INTERNAL_TOKEN", "").strip()

# Обратный мост бот → vpn-admin: выдача/учёт планов прокси и AmneziaWG
# после оплаты. Тот же секрет, заголовок X-Internal-Token.
VPN_ADMIN_INTERNAL_URL = os.getenv("VPN_ADMIN_INTERNAL_URL", "http://127.0.0.1:8000").rstrip("/")

# ============ AUTH ============
MAX_AUTH_ATTEMPTS = 3  # Максимум попыток ввода ключа перед блокировкой

# ============ BANNER ============
# v4 is the legacy visual set and is exposed as theme 2. Its selector banner
# has a dedicated legacy-style asset; the other stage files stay in v4.
BANNER_DIR = os.path.join(os.path.dirname(__file__), "static", "banners", "v4")
BANNER_FILENAMES = {
    name: f"{name}.png"
    for name in (
        "menu", "subscription", "keys", "mtproto", "traffic", "settings", "happ", "amneziawg", "referral",
        "promo", "info", "privacy", "agreement", "support",
        "tariff-start", "tariff-plus", "tariff-pro", "tariff-ultra",
        "tariff-custom", "connected", "theme",
    )
}
BANNER_FILENAMES["payment_created"] = "payment-created.png"
BANNER_PATHS = {
    name: os.path.join(BANNER_DIR, filename)
    for name, filename in BANNER_FILENAMES.items()
}
BANNER_THEME_DIRS = {
    theme: os.path.join(os.path.dirname(BANNER_DIR), theme)
    for theme in ("theme1", "theme2", "theme3")
}
BANNER_THEME_PATHS = {
    "theme1": {
        name: os.path.join(
            BANNER_THEME_DIRS["theme1"], filename,
        )
        for name, filename in BANNER_FILENAMES.items()
    },
    # Existing v4 banners are the user's requested legacy theme 2. The
    # selector itself needs its own banner because v4 predates theme choice.
    "theme2": dict(
        BANNER_PATHS,
        theme=os.path.join(BANNER_THEME_DIRS["theme2"], "theme.png"),
    ),
    "theme3": {
        name: os.path.join(
            BANNER_THEME_DIRS["theme3"], filename,
        )
        for name, filename in BANNER_FILENAMES.items()
    },
}

# ============ LOGGING ============
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# ============ PLATEGA PAYMENTS ============
PLATEGA_MERCHANT_ID = os.getenv("PLATEGA_MERCHANT_ID", "").strip()
PLATEGA_SECRET = os.getenv("PLATEGA_SECRET", "").strip()
PLATEGA_BASE_URL = os.getenv("PLATEGA_BASE_URL", "https://app.platega.io").rstrip("/")
PLATEGA_RETURN_URL = os.getenv("PLATEGA_RETURN_URL", "https://t.me/deyttbot").strip()
PLATEGA_FAILED_URL = os.getenv("PLATEGA_FAILED_URL", "https://t.me/deyttbot").strip()
PLATEGA_CALLBACK_HOST = os.getenv("PLATEGA_CALLBACK_HOST", "127.0.0.1").strip()
PLATEGA_CALLBACK_PORT = int(os.getenv("PLATEGA_CALLBACK_PORT", "8091"))
PLATEGA_PAYMENT_TIMEOUT_SECONDS = max(60, int(os.getenv("PLATEGA_PAYMENT_TIMEOUT_SECONDS", "1800")))

# ============ ПРОДАЖИ ============
# Оставьте пустым, чтобы не требовать подписку на канал до его настройки.
REQUIRED_CHANNEL_ID = os.getenv("REQUIRED_CHANNEL_ID", "").strip()
REQUIRED_CHANNEL_URL = os.getenv("REQUIRED_CHANNEL_URL", "")
TRIAL_DAYS = max(1, int(os.getenv("TRIAL_DAYS", "1")))
TARIFFS = {}
for _code, _tariff in PRESET_TARIFFS.items():
    TARIFFS[_code] = {
        "name": _tariff.name,
        "devices": _tariff.devices,
        "months": _tariff.months,
        "rubles": _tariff.price_rub,
        "stars": _tariff.price_stars,
    }
# Custom prices interpolate the finished plans. Their anchor points must always
# exactly match each named plan for both RUB and Telegram Stars.
CUSTOM_TARIFFS_BY_DEVICES = {
    devices: dict(prices) for devices, prices in CUSTOM_DEVICE_PRICES.items()
}
for _tariff in TARIFFS.values():
    CUSTOM_TARIFFS_BY_DEVICES[_tariff["devices"]]["stars"] = _tariff["stars"]
