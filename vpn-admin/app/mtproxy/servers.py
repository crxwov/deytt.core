"""Справочник узлов (servers) и синхронизация их конфигураций."""

from __future__ import annotations

import logging
from typing import Any

from app.config import settings

from .deploy import deploy_node_config

logger = logging.getLogger(__name__)

# ── запросы к справочнику серверов ───────────────────────────────────────────

SERVER_SELECT = (
    "SELECT id, COALESCE(name, region, host), host, domain, region, ssh_host, ssh_user, "
    "ssh_port, ssh_fingerprint, mtproxy_enabled, COALESCE(mtproxy_endpoint, ''), "
    "COALESCE(mtproxy_port, 443), COALESCE(mtproxy_tls_domain, ''), "
    "COALESCE(mtproxy_config_hash, ''), mtproxy_installed_at, COALESCE(mtproxy_transport, 'ssh') "
    "FROM servers WHERE COALESCE(mtproxy_enabled, FALSE)"
)
SERVER_SELECT_ANY = SERVER_SELECT.replace(
    "FROM servers WHERE COALESCE(mtproxy_enabled, FALSE)",
    "FROM servers",
)


def _server_dict_from_row(row) -> dict[str, Any]:
    return {
        "id": row[0], "name": row[1], "host": row[2], "domain": row[3], "region": row[4],
        "ssh_host": row[5] or row[2], "ssh_user": row[6] or "root", "ssh_port": row[7] or 22,
        "ssh_fingerprint": row[8] or "", "mtproxy_enabled": bool(row[9]),
        "mtproxy_endpoint": row[10] or row[3] or row[2], "mtproxy_port": int(row[11] or 443),
        "mtproxy_tls_domain": row[12], "mtproxy_config_hash": row[13],
        "mtproxy_installed_at": row[14], "mtproxy_transport": (row[15] or "ssh"),
        "mtproxy_config_dir": str(settings.mtproxy_remote_config_path).rsplit("/", 1)[0],
    }


async def _list_enabled_servers(d) -> list[dict[str, Any]]:
    rows = await (await d.execute(SERVER_SELECT)).fetchall()
    return [_server_dict_from_row(row) for row in rows]


async def list_enabled_servers(db) -> list[dict[str, Any]]:
    async with db.connect() as d:
        return await _list_enabled_servers(d)


async def active_proxies_for_server(d, server_id: int) -> list[dict[str, Any]]:
    rows = await (await d.execute(
        "SELECT name, secret_hex, max_conns, quota_bytes, expires_at FROM tg_proxies "
        "WHERE server_id=? AND status='active' ORDER BY name",
        (server_id,),
    )).fetchall()
    return [
        {"name": r[0], "secret_hex": r[1], "max_conns": r[2], "quota_bytes": r[3],
         "expires_at": r[4]}
        for r in rows
    ]


async def sync_server_in_transaction(
    d, server_id: int, *, force: bool = False,
    allow_disabled: bool = False,
) -> dict[str, Any]:
    """Deploy the state visible in an open DB transaction before committing it."""
    query = SERVER_SELECT_ANY if allow_disabled else SERVER_SELECT
    rows = await (await d.execute(query)).fetchall()
    servers = [_server_dict_from_row(row) for row in rows]
    server = next((s for s in servers if s["id"] == server_id), None)
    if not server:
        raise RuntimeError("узел не включён для Telegram-прокси")
    proxies = await active_proxies_for_server(d, server_id)
    result = await deploy_node_config(server, proxies, force=force)
    if result["changed"]:
        await d.execute(
            "UPDATE servers SET mtproxy_config_hash=?, updated_at=NOW() WHERE id=?",
            (result["hash"], server_id),
        )
    return result


async def sync_server(db, server_id: int, *, force: bool = False,
                      allow_disabled: bool = False) -> dict[str, Any]:
    async with db.connect() as d:
        result = await sync_server_in_transaction(
            d, server_id, force=force, allow_disabled=allow_disabled,
        )
        await d.commit()
        return result


async def sync_all(db) -> list[dict[str, Any]]:
    results = []
    for server in await list_enabled_servers(db):
        try:
            res = await sync_server(db, int(server["id"]))
            results.append({"server_id": server["id"], **res})
        except Exception as exc:  # noqa: BLE001
            logger.warning("[MTPROXY] sync failed server_id=%s: %s", server["id"], exc)
            results.append({"server_id": server["id"], "error": str(exc)})
    return results
