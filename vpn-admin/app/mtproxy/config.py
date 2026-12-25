"""Генерация секретов, ссылок и конфигурации узла mtprotoproxy.

Архитектура и выбор движка — см. app/mtproxy/__init__.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets as py_secrets
import string
from datetime import datetime
from typing import Any, Iterable

from app.config import settings

logger = logging.getLogger(__name__)

HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
NAME_RE = re.compile(r"^[a-z0-9_]{2,64}$")
HOSTNAME_RE = re.compile(r"^(?!-)[A-Za-z0-9.-]{1,253}(?<!-)$")
VALID_MODES = ("tls", "secure", "classic")
CONFIG_HEADER = "# сгенерировано vpn-admin — ручные правки будут затёрты при синхронизации\n"
_UNSET = object()

# ── секреты и ссылки ────────────────────────────────────────────────────────

def generate_secret() -> str:
    """32 hex-символа — нативный формат секрета mtprotoproxy."""
    return py_secrets.token_hex(16)


def generate_proxy_name(tg_id: int) -> str:
    """Имя пользователя внутри движка: читаемое и гарантированно уникальное."""
    if not (1 <= int(tg_id) < 2 ** 63):
        raise ValueError("некорректный tg_id")
    return f"tg{int(tg_id)}_{''.join(py_secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))}"


def secret_for_link(mode: str, secret_hex: str, tls_domain: str) -> str:
    """Секрет в виде, который понимает приложение Telegram в ссылке.

    tls: 'ee' + secret + hex(домен) — fake-TLS; secure: 'dd' + secret —
    случайные пейджинги; classic: raw secret.
    """
    if mode == "tls":
        if not tls_domain:
            raise ValueError("для режима tls нужен домен")
        return "ee" + secret_hex + tls_domain.encode("ascii").hex()
    if mode == "secure":
        return "dd" + secret_hex
    if mode == "classic":
        return secret_hex
    raise ValueError(f"неизвестный режим {mode}")


def build_proxy_link(endpoint: str, port: int, mode: str, secret_hex: str,
                     tls_domain: str, *, tme: bool = False) -> str:
    from urllib.parse import urlencode

    params = {
        "server": endpoint,
        "port": int(port),
        "secret": secret_for_link(mode, secret_hex, tls_domain),
    }
    base = "https://t.me/proxy" if tme else "tg://proxy"
    return f"{base}?{urlencode(params, safe=':')}"


# ── генерация конфигурации узла ──────────────────────────────────────────────

def _config_str(value: str) -> str:
    return json.dumps(value)


def render_node_config(
    proxies: Iterable[dict[str, Any]],
    *,
    port: int,
    tls_domain: str = "",
    metrics_port: int | None = None,
    listen_ipv4: Any = _UNSET,
    listen_ipv6: Any = _UNSET,
) -> str:
    """Собрать config.py узла из активных ключей.

    Значения проходят строгую валидацию до подстановки: в файл попадают только
    safe-строки, поэтому генерация не даёт выполнить произвольный Python.
    """
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError("некорректный порт узла")

    users: dict[str, str] = {}
    limits: dict[str, int] = {}
    quotas: dict[str, int] = {}
    expirations: dict[str, str] = {}

    for row in proxies:
        name = str(row["name"])
        secret = str(row["secret_hex"])
        if not NAME_RE.fullmatch(name):
            raise ValueError(f"некорректное имя ключа: {name}")
        if not HEX32_RE.fullmatch(secret):
            raise ValueError(f"некорректный секрет у {name}")
        if name in users:
            raise ValueError(f"дублируется имя ключа: {name}")
        users[name] = secret

        raw_conns = row.get("max_conns")
        # 0 обязан остаться 0 и быть отвергнутым: `or default` прятал ошибку данных
        max_conns = int(raw_conns if raw_conns is not None else settings.mtproxy_default_max_conns)
        if not 1 <= max_conns <= 512:
            raise ValueError(f"некорректный лимит подключений у {name}")
        limits[name] = max_conns

        quota_bytes = int(row.get("quota_bytes") or 0)
        if quota_bytes < 0:
            raise ValueError(f"отрицательная квота у {name}")
        if quota_bytes > 0:
            quotas[name] = quota_bytes

        expires_at = row.get("expires_at")
        if expires_at:
            if not isinstance(expires_at, datetime):
                expires_at = datetime.fromisoformat(str(expires_at))
            # движок стабильной ветки ждёт строку "DD/MM/YYYY"
            expirations[name] = expires_at.strftime("%d/%m/%Y")

    tls_enabled = bool(tls_domain)
    if tls_enabled and not HOSTNAME_RE.fullmatch(tls_domain):
        raise ValueError("некорректный TLS-домен узла")

    modes = {
        # classic остаётся включённым при отсутствии домена: иначе узел не
        # сможет принимать ссылки вообще. secure включает 'dd'-режим.
        "classic": not tls_enabled,
        "secure": True,
        "tls": tls_enabled,
    }

    if listen_ipv4 is not _UNSET and listen_ipv4 not in ("127.0.0.1", "0.0.0.0"):
        raise ValueError("некорректный LISTEN_ADDR_IPV4")
    if listen_ipv6 is not _UNSET and listen_ipv6 not in (None, "::1", "::"):
        raise ValueError("некорректный LISTEN_ADDR_IPV6")

    lines = [CONFIG_HEADER]
    lines.append(f"PORT = {port}")
    if listen_ipv4 is not _UNSET:
        lines.append(f"LISTEN_ADDR_IPV4 = {_config_str(listen_ipv4)}")
    if listen_ipv6 is not _UNSET:
        lines.append("LISTEN_ADDR_IPV6 = None" if listen_ipv6 is None else f"LISTEN_ADDR_IPV6 = {_config_str(listen_ipv6)}")
    if metrics_port:
        lines.append(f"METRICS_PORT = {int(metrics_port)}")
        # наружный доступ к метрикам не нужен: снимаем по SSH с localhost
        lines.append('METRICS_LISTEN_ADDR_IPV4 = "127.0.0.1"')
    lines.append(f"MODES = {{" + ", ".join(
        f'"{k}": {"True" if v else "False"}' for k, v in modes.items()
    ) + "}")
    if tls_enabled:
        lines.append(f"TLS_DOMAIN = {_config_str(tls_domain)}")
    lines.append("USERS = " + _dict_repr(users))
    lines.append("USER_MAX_TCP_CONNS = " + _dict_repr(limits))
    lines.append("USER_DATA_QUOTA = " + _dict_repr(quotas))
    lines.append("USER_EXPIRATIONS = " + _dict_repr(expirations))
    return "\n".join(lines) + "\n"


def _dict_repr(mapping: dict) -> str:
    """python-dict из скалярных значений; ключи уже валидированы."""
    items = [f"{json.dumps(key)}: {json.dumps(value)}" for key, value in mapping.items()]
    return "{" + ", ".join(items) + "}"


def config_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


