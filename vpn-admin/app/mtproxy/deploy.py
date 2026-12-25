"""Деплой конфигурации и bootstrap движка mtprotoproxy на узле."""

from __future__ import annotations

import asyncio
import logging
import re
import shlex
from typing import Any

from app.config import (
    MTPROXY_PINNED_SOURCE_SHA256,
    MTPROXY_PINNED_SOURCE_URL,
    settings,
)

from .config import config_hash, render_node_config
from .runners import (
    DEPLOY_TIMEOUT_SECONDS,
    _exec,
    _exec_state,
    _reload_service,
    _server_lock,
    _upload_config,
    open_runner,
    restricted_operation,
)

logger = logging.getLogger(__name__)

MTPROXY_MUTABLE_SOURCE_URL = (
    "https://github.com/alexbers/mtprotoproxy/archive/refs/heads/stable.tar.gz"
)


def _bootstrap_source() -> tuple[str, str]:
    """Resolve a verifiable engine source, upgrading legacy empty env values."""
    source = str(settings.mtproxy_source_url or "").strip()
    digest = str(settings.mtproxy_source_sha256 or "").strip().lower()
    if not digest and source in (MTPROXY_MUTABLE_SOURCE_URL, MTPROXY_PINNED_SOURCE_URL):
        return MTPROXY_PINNED_SOURCE_URL, MTPROXY_PINNED_SOURCE_SHA256
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RuntimeError("MTPROXY_SOURCE_SHA256 должен быть задан 64-символьным SHA-256")
    return source, digest

def _deploy_sync(server: dict[str, Any], content: str, force: bool) -> dict[str, Any]:
    digest = config_hash(content)
    if not force and str(server.get("mtproxy_config_hash") or "") == digest:
        return {"changed": False, "hash": digest, "users": _count_users(content)}
    if settings.mtproxy_restricted_control:
        restricted_operation(server, "apply", content)
        return {"changed": True, "hash": digest, "users": _count_users(content)}
    runner = open_runner(server)
    try:
        _exec(runner, f"mkdir -p {shlex.quote(str(server.get('mtproxy_config_dir') or '/etc/mtprotoproxy'))}")
        path = settings.mtproxy_remote_config_path
        _upload_config(runner, path, content)
        _reload_service(runner)
    finally:
        runner.close()
    return {"changed": True, "hash": digest, "users": _count_users(content)}


def _count_users(content: str) -> int:
    match = re.search(r"^USERS = \{(.*)\}$", content, re.MULTILINE)
    if not match or not match.group(1).strip():
        return 0
    return match.group(1).count("\":")


async def deploy_node_config(server: dict[str, Any], proxies: list[dict[str, Any]],
                             *, force: bool = False) -> dict[str, Any]:
    """Пересобрать и применить конфигурацию узла из списка активных ключей."""
    tls_domain = str(server.get("mtproxy_tls_domain") or settings.mtproxy_default_tls_domain or "")
    advertised_port = int(server["mtproxy_port"])
    if advertised_port == 443 and tls_domain:
        content = render_node_config(
            proxies,
            port=2053,
            tls_domain=tls_domain,
            metrics_port=settings.mtproxy_metrics_port,
            listen_ipv4="127.0.0.1",
            listen_ipv6=None,
        )
    else:
        content = render_node_config(
            proxies,
            port=advertised_port,
            tls_domain=tls_domain,
            metrics_port=settings.mtproxy_metrics_port,
        )
    async with _server_lock(int(server["id"])):
        result = await asyncio.wait_for(
            asyncio.to_thread(_deploy_sync, server, content, force),
            timeout=DEPLOY_TIMEOUT_SECONDS,
        )
    logger.info("[MTPROXY] node server_id=%s config %s (users=%s)",
                server.get("id"), "applied" if result["changed"] else "already in sync",
                result["users"])
    return result


UNIT_TEMPLATE = """[Unit]
Description=MTProto proxy (mtprotoproxy, per-user keys managed by vpn-admin)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=mtproxy
WorkingDirectory={remote_dir}
ExecStart=/usr/bin/python3 {remote_dir}/mtprotoproxy.py {config_path}
ExecReload=/bin/kill -USR2 $MAINPID
Restart=always
RestartSec=3
LimitNOFILE=65536
AmbientCapabilities=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectSystem=strict
ProtectHome=true
ProtectProc=invisible
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=true
LockPersonality=true
RestrictSUIDSGID=true

[Install]
WantedBy=multi-user.target
"""


def _bootstrap_sync(server: dict[str, Any]) -> dict[str, Any]:
    """Установить движок и systemd-юнит; идемпотентно."""
    source_url, digest = _bootstrap_source()
    remote_dir = shlex.quote(settings.mtproxy_remote_dir)
    service = shlex.quote(settings.mtproxy_service_name)
    source = shlex.quote(source_url)
    port = int(server["mtproxy_port"])

    runner = open_runner(server)
    try:
        _exec(runner, "python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)'")
        _exec(runner, "test -e /usr/bin/python3 || (apt-get update -qq && apt-get install -y -qq python3) > /dev/null")
        _exec(runner, "command -v curl >/dev/null || (apt-get update -qq && apt-get install -y -qq curl) > /dev/null")

        out = _exec(runner, "id -u mtproxy 2>/dev/null || echo missing")
        if out.strip() == "missing":
            _exec(runner, "useradd --system --shell /usr/sbin/nologin --home-dir /opt/mtprotoproxy --create-home mtproxy")

        _exec(runner, f"mkdir -p {remote_dir} /etc/mtprotoproxy")
        already = _exec(runner, f"test -f {remote_dir}/mtprotoproxy.py && echo yes || echo no")
        if already.strip() != "yes":
            _exec(runner,
                  f"curl --proto '=https' --tlsv1.2 -fsSL --retry 2 --max-time 120 {source} -o /tmp/mtprotoproxy.tgz && "
                  f"echo {shlex.quote(digest)}'  /tmp/mtprotoproxy.tgz' | sha256sum -c - && "
                  f"tar -xzf /tmp/mtprotoproxy.tgz -C /tmp && "
                  f"install -d {remote_dir} && "
                  f"cp -a /tmp/mtprotoproxy-stable/. {remote_dir}/ && "
                  f"rm -rf /tmp/mtprotoproxy.tgz /tmp/mtprotoproxy-stable", timeout=180)

        unit_path = f"/etc/systemd/system/{settings.mtproxy_service_name}"
        unit = UNIT_TEMPLATE.format(remote_dir=settings.mtproxy_remote_dir,
                                    config_path=settings.mtproxy_remote_config_path)
        runner.write_file(unit_path, unit)
        _exec(runner, f"systemctl daemon-reload && systemctl enable {service}")

        port_busy = _exec(runner,
                          f"ss -ltnH 'sport = :{port}' 2>/dev/null | grep -q . && echo busy || echo free")
        if port_busy.strip() == "busy" and _exec_state(runner, f"systemctl is-active {service}") != "active":
            raise RuntimeError(f"порт {port} уже занят другим сервисом")
        return {"ok": True, "port": port}
    finally:
        runner.close()


async def bootstrap_node(server: dict[str, Any]) -> dict[str, Any]:
    """Поставить движок на узел (нужен включённый mtproxy_enabled у сервера)."""
    async with _server_lock(int(server["id"])):
        return await asyncio.wait_for(
            asyncio.to_thread(_bootstrap_sync, server), timeout=240,
        )
