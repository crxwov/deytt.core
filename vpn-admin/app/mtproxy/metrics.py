"""Снятие Prometheus-метрик mtprotoproxy и накопление статистики по узлам."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

from app.config import settings

from .runners import _exec, open_runner, restricted_operation
from .servers import _list_enabled_servers

logger = logging.getLogger(__name__)

METRIC_LINE_RE = re.compile(
    r"^(?P<name>[a-zA-Z_]+)\{user=\"(?P<user>[^\"]+)\"\s*\}\s+(?P<value>[\d.eE+ -]+?)\s*$"
)
UPTIME_LINE_RE = re.compile(r"^(?P<prefix>[a-zA-Z_]+?)uptime\s+(?P<value>\d+(?:\.\d+)?)\s*$")

# ── метрики и накопленная статистика ────────────────────────────────────────

def _fetch_metrics_sync(server: dict[str, Any]) -> str:
    if settings.mtproxy_restricted_control:
        return restricted_operation(server, "metrics")
    runner = open_runner(server)
    try:
        port = int(settings.mtproxy_metrics_port)
        return _exec(runner, f"curl -fsS --max-time 6 http://127.0.0.1:{port}/", timeout=15)
    finally:
        runner.close()


def parse_metrics(text: str) -> dict[str, Any]:
    """Разобрать prometheus-вывод mtprotoproxy.

    Возвращает epoch (дата-время старта процесса, стабильна между снятиями до
    рестарта) и словарик метрик на каждого пользователя движка.
    """
    users: dict[str, dict[str, int]] = {}
    uptime: float | None = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = UPTIME_LINE_RE.match(line)
        if m:
            uptime = float(m.group("value"))
            continue
        m = METRIC_LINE_RE.match(line)
        if not m:
            continue
        name = m.group("name")
        suffix = name.rsplit("mtprotoproxy_user_", 1)[-1] if "mtprotoproxy_user_" in name else name
        key = {
            "connects": "connects",
            "connects_curr": "curr_connects",
            "octets": "octets",
            "octets_from": "octets_from",
            "octets_to": "octets_to",
        }.get(suffix)
        if not key:
            continue
        try:
            value = int(float(m.group("value")))
        except ValueError:
            continue
        users.setdefault(m.group("user"), {})[key] = value

    epoch = ""
    if uptime is not None:
        started = time.time() - uptime
        epoch = datetime.fromtimestamp(started, tz=timezone.utc).strftime("%Y%m%d%H%M%S")
    return {"epoch": epoch, "users": users}


EPOCH_JITTER_TOLERANCE_SECONDS = 5


def _parse_epoch_ts(epoch: str) -> float | None:
    if not epoch or len(epoch) != 14 or not epoch.isdigit():
        return None
    try:
        return (
            datetime.strptime(epoch, "%Y%m%d%H%M%S")
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )
    except ValueError:
        return None


def _same_process_epoch(
    prev_epoch: str,
    curr_epoch: str,
    prev_octets: int,
    curr_octets: int,
    prev_connects: int,
    curr_connects: int,
) -> bool:
    if curr_octets < prev_octets or curr_connects < prev_connects:
        return False
    if not prev_epoch or not curr_epoch:
        return False
    if prev_epoch == curr_epoch:
        return True
    prev_ts = _parse_epoch_ts(prev_epoch)
    curr_ts = _parse_epoch_ts(curr_epoch)
    if prev_ts is None or curr_ts is None:
        return False
    return abs(curr_ts - prev_ts) <= EPOCH_JITTER_TOLERANCE_SECONDS


async def fetch_node_metrics(server: dict[str, Any]) -> dict[str, Any]:
    text = await asyncio.wait_for(
        asyncio.to_thread(_fetch_metrics_sync, server), timeout=25,
    )
    return parse_metrics(text)


async def record_node_stats(d, server_id: int, metrics: dict[str, Any]) -> int:
    """Обновить live-колонки и накопленные счётчики по метрикам одного узла."""
    rows = await (await d.execute(
        "SELECT id, name FROM tg_proxies WHERE server_id=? AND status='active'",
        (server_id,),
    )).fetchall()
    epoch = metrics.get("epoch") or ""
    applied = 0
    for proxy_id, name in ((row[0], row[1]) for row in rows):
        stats = metrics.get("users", {}).get(name)
        if not stats:
            continue
        curr = int(stats.get("curr_connects", 0))
        octets = int(stats.get("octets", 0))
        connects = int(stats.get("connects", 0))

        prev = await (await d.execute(
            "SELECT counter_epoch, checkpoint_octets, total_octets, "
            "checkpoint_connects, total_connects FROM tg_proxy_counters WHERE proxy_id=?",
            (proxy_id,),
        )).fetchone()
        same_epoch = bool(
            prev
            and _same_process_epoch(
                str(prev[0] or ""),
                epoch,
                int(prev[1]),
                octets,
                int(prev[3]),
                connects,
            )
        )
        if prev and same_epoch:
            base_octets = int(prev[2])
            delta_octets = max(0, octets - int(prev[1]))
            base_connects = int(prev[4])
            delta_connects = max(0, connects - int(prev[3]))
        else:
            base_octets = int(prev[2]) if prev else 0
            base_connects = int(prev[4]) if prev else 0
            delta_octets = max(0, octets) if prev else 0
            delta_connects = max(0, connects) if prev else 0
        total_octets = base_octets + delta_octets
        total_connects = base_connects + delta_connects

        if epoch and prev and not same_epoch:
            await d.execute(
                "UPDATE tg_proxy_counters SET counter_epoch=?, checkpoint_octets=?, "
                "total_octets=?, checkpoint_connects=?, total_connects=?, updated_at=NOW() "
                "WHERE proxy_id=?",
                (epoch, octets, total_octets, connects, total_connects, proxy_id),
            )
        elif prev:
            await d.execute(
                "UPDATE tg_proxy_counters SET checkpoint_octets=?, total_octets=?, "
                "checkpoint_connects=?, total_connects=?, updated_at=NOW() WHERE proxy_id=?",
                (octets, total_octets, connects, total_connects, proxy_id),
            )
        else:
            await d.execute(
                "INSERT INTO tg_proxy_counters (proxy_id, counter_epoch, checkpoint_octets, "
                "total_octets, checkpoint_connects, total_connects) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (proxy_id, epoch, octets, total_octets, connects, total_connects),
            )

        if curr > 0:
            await d.execute(
                "UPDATE tg_proxies SET curr_connects=?, last_seen_at=NOW() WHERE id=?",
                (curr, proxy_id),
            )
        else:
            await d.execute("UPDATE tg_proxies SET curr_connects=0 WHERE id=? AND curr_connects<>0",
                            (proxy_id,))
        applied += 1
    return applied


async def collect_enabled_nodes_stats(db) -> int:
    """Снять метрики со всех включённых узлов; используется мониторингом и sync."""
    async with db.connect() as d:
        servers = await _list_enabled_servers(d)
    total = 0
    for server in servers:
        try:
            metrics = await fetch_node_metrics(server)
        except Exception as exc:  # noqa: BLE001 — деградация узла не роняет цикл
            logger.warning("[MTPROXY] metrics fetch failed server_id=%s: %s", server["id"], exc)
            continue
        try:
            async with db.connect() as d:
                total += await record_node_stats(d, int(server["id"]), metrics)
                await d.commit()
        except Exception:
            logger.exception("[MTPROXY] stats write failed server_id=%s", server["id"])
    return total


