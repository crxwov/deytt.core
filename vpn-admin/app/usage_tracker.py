"""Persistent client traffic counters and public-IP history."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.client_identity import extract_hysteria_sub_token, hysteria_client_id_matches
from app.database import db
from app._protocols.stats import HYSTERIA_STATS_PORTS
from app.protocols import protocols
from app.personal_lte import lte_month_period
from app.vpn_diagnostics import log_vpn_traffic

logger = logging.getLogger(__name__)
SNAPSHOT_INTERVAL_SECONDS = 15
AWG_ENFORCE_INTERVAL_SECONDS = 60
ACTIVE_TRAFFIC_SECONDS = 15 * 60
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


def format_bytes(value: int) -> str:
    value = max(0, int(value or 0))
    for unit, size in (("GiB", 1024 ** 3), ("MiB", 1024 ** 2), ("KiB", 1024)):
        if value >= size:
            return f"{value / size:.2f} {unit}"
    return f"{value} B"


async def cleanup_telemetry_history() -> None:
    async with db._pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM traffic_usage_buckets
            WHERE (granularity = 'minute' AND bucket_start < NOW() - INTERVAL '7 days')
               OR (granularity = 'hour' AND bucket_start < NOW() - INTERVAL '90 days')
               OR (granularity = 'day' AND bucket_start < NOW() - INTERVAL '24 months')
        """)
        await conn.execute(
            "DELETE FROM app_client_events WHERE created_at < NOW() - INTERVAL '30 days'"
        )


def normalize_public_ip(value: Any) -> str | None:
    """Return a canonical IP while rejecting Hysteria `/online` counters."""
    candidate = str(value or "").strip()
    if not candidate or ("." not in candidate and ":" not in candidate):
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _boot_id() -> str:
    try:
        return BOOT_ID_PATH.read_text(encoding="ascii").strip()
    except OSError:
        return "unknown-boot"


def _merge_recent_activity(
    totals: dict[int, dict[str, Any]],
    runtime_states: dict[int, dict[str, Any]],
    *,
    now: datetime | None = None,
) -> None:
    """Use recent counter changes for protocols without presence telemetry."""
    for client_id, item in totals.items():
        last_seen_at = item.get("last_seen_at")
        if not isinstance(last_seen_at, datetime):
            continue
        current = now or (
            datetime.now(last_seen_at.tzinfo) if last_seen_at.tzinfo else datetime.now()
        )
        age_seconds = max(0, (current - last_seen_at).total_seconds())
        if age_seconds >= ACTIVE_TRAFFIC_SECONDS:
            continue
        state = runtime_states.setdefault(
            client_id, {"online": False, "last_handshake": "never"}
        )
        state["online"] = True
        if state.get("last_handshake") in (None, "never"):
            state["last_handshake"] = last_seen_at.isoformat()


def _hysteria_runtime_owners(
    clients: list[dict[str, Any]], runtime_ids: set[str]
) -> dict[str, int]:
    """Resolve each live Hysteria id to one active client row.

    Hysteria auth is user/subscription based. Depending on which active row is
    selected by the auth query, the returned runtime id can end in a WireGuard
    row id even though the traffic came from a multi subscription. Keep one
    owner per runtime id so traffic and presence are not duplicated.
    """
    owners: dict[str, int] = {}
    for runtime_id in runtime_ids:
        candidates = [
            client for client in clients
            if hysteria_client_id_matches(
                runtime_id,
                client_db_id=client["id"],
                client_name=client["name"],
                config=client["config"] or "",
                tg_username=client["username"] or "",
                subscription_token=client.get("sub_token", "") or "",
            )
        ]
        if not candidates:
            continue
        owner = min(
            candidates,
            key=lambda client: (
                0 if client["type"] in ("hysteria", "multi") else 1,
                client["id"],
            ),
        )
        owners[runtime_id] = owner["id"]
    return owners


def _apply_awg_observation(
    client: dict[str, Any],
    live: dict[str, Any],
    observations: list[tuple[str, int, int]],
    runtime_states: dict[int, dict[str, Any]],
    public_ips: set[str],
) -> None:
    """AWG-байты снимаются со всякой строки клиента, у которой есть pubkey.

    Раньше наблюдение жило внутри hysteria-веток и терялось для wireguard-
    строк, которые hysteria_runtime_owners «проглотил» как владельца runtime
    (регресс 2026-09-15: владелец аккаунта сжёг 3 ГБ, а used стоял на нуле).
    """
    key = (client["client_pubkey"] or "").strip()[:8]
    stats = live.get(key) if key else None
    if not stats:
        return
    observations.append((
        f"awg:{stats.get('interface', 'unknown')}",
        int(stats.get("rx_bytes", 0) or 0),
        int(stats.get("tx_bytes", 0) or 0),
    ))
    state = runtime_states.setdefault(
        client["id"], {"online": False, "last_handshake": "never"}
    )
    if state.get("last_handshake") in (None, "never"):
        state["last_handshake"] = stats.get("last_handshake", "never")
    if stats.get("online"):
        state["online"] = True
        endpoint_ip = normalize_public_ip(stats.get("endpoint_ip"))
        if endpoint_ip:
            public_ips.add(endpoint_ip)


def _propagate_subscription_activity(
    clients: list[dict[str, Any]],
    runtime_states: dict[int, dict[str, Any]],
) -> None:
    """Expose one user's active multi-protocol session on its Hysteria row.

    Xray exposes counters per Telegram subscription, while the admin UI still
    renders the separate Hysteria and AWG records. The canonical counter owner
    can therefore be a different row from the one the operator is looking at.
    Propagate only an already-observed online state; this never turns cumulative
    historical traffic into a live connection.
    """
    active_by_tg_id: dict[int, dict[str, Any]] = {}
    for client in clients:
        tg_id = client["tg_id"]
        state = runtime_states.get(client["id"], {})
        if tg_id is None or tg_id <= 0 or not state.get("online"):
            continue
        current = active_by_tg_id.get(tg_id)
        if current is None or client["id"] < current["client_id"]:
            active_by_tg_id[tg_id] = {
                "client_id": client["id"],
                "last_handshake": state.get("last_handshake", "active"),
            }

    for client in clients:
        if client["type"] not in ("hysteria", "multi"):
            continue
        activity = active_by_tg_id.get(client["tg_id"])
        if activity is None:
            continue
        state = runtime_states.setdefault(
            client["id"], {"online": False, "last_handshake": "never"}
        )
        state["online"] = True
        state["last_handshake"] = activity["last_handshake"]


class UsageTracker:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._current: dict[int, dict[str, Any]] = {}
        self._has_completed_snapshot = False
        self.last_snapshot_at: datetime | None = None
        self._last_snapshot_monotonic: float | None = None
        self._last_snapshot_succeeded = False

    def has_fresh_snapshot(self) -> bool:
        return (
            self._last_snapshot_succeeded
            and self._last_snapshot_monotonic is not None
            and time.monotonic() - self._last_snapshot_monotonic
            <= 3 * SNAPSHOT_INTERVAL_SECONDS
        )

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="client-usage-tracker")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        # Capture counters one last time while protocol services are still available.
        try:
            await self.snapshot()
        except Exception:
            self._last_snapshot_succeeded = False

    async def _run(self) -> None:
        next_enforce = 0.0
        next_telemetry_cleanup = 0.0
        while True:
            try:
                await self.snapshot()
            except asyncio.CancelledError:
                raise
            except Exception:
                self._last_snapshot_succeeded = False
                logger.exception("[USAGE] periodic snapshot failed")
            else:
                # Раз в минуту — принуждение месячных квот AmneziaWG
                # (накопление дельт + отзыв перерасхода/просрочки).
                now = time.monotonic()
                if now >= next_enforce:
                    next_enforce = now + AWG_ENFORCE_INTERVAL_SECONDS
                    from app.awg_quota import enforce_awg_plans
                    try:
                        await enforce_awg_plans(db)
                    except Exception:
                        logger.exception("[USAGE] quota enforcement failed")
                if now >= next_telemetry_cleanup:
                    next_telemetry_cleanup = now + 24 * 60 * 60
                    try:
                        await cleanup_telemetry_history()
                    except Exception:
                        logger.exception("[USAGE] telemetry retention cleanup failed")
            await asyncio.sleep(SNAPSHOT_INTERVAL_SECONDS)

    async def snapshot(self) -> dict[int, dict[str, Any]]:
        """Persist one runtime sample and return lifetime totals by client id."""
        async with self._lock:
            async with db._pool.acquire() as conn:
                hysteria_profiles = await conn.fetch("""
                    SELECT port FROM obfuscation_profiles
                    WHERE protocol = 'hysteria2'
                """)
            configured_hysteria_ports = {
                9999 + int(profile["port"]) - 8443 for profile in hysteria_profiles
            }
            hysteria_probe_ports = set(HYSTERIA_STATS_PORTS) | configured_hysteria_ports
            live, hysteria, online, xray = await asyncio.gather(
                protocols.get_live_stats(),
                protocols.get_hysteria_stats(hysteria_probe_ports),
                protocols.get_hysteria_online_clients(hysteria_probe_ports),
                protocols.get_xray_stats(),
            )
            source_results = {"awg": live, "xray": xray}
            missing_sources = sorted(
                source for source, result in source_results.items()
                if not getattr(result, "source_available", False)
            )
            hysteria_traffic_ports = set(getattr(hysteria, "available_ports", ()))
            hysteria_online_ports = set(getattr(online, "available_ports", ()))
            expected_hysteria_ports = (
                configured_hysteria_ports | hysteria_traffic_ports | hysteria_online_ports
            )
            if expected_hysteria_ports - hysteria_traffic_ports:
                missing_sources.append("hysteria")
            if expected_hysteria_ports - hysteria_online_ports:
                missing_sources.append("hysteria_online")
            snapshot_complete = not missing_sources
            if missing_sources:
                logger.warning(
                    "[USAGE] incomplete protocol statistics snapshot; unavailable: %s",
                    ", ".join(missing_sources),
                )

            boot_id = _boot_id()
            month_period = lte_month_period()
            runtime_states: dict[int, dict[str, Any]] = {}

            async with db._pool.acquire() as conn:
                clients = await conn.fetch("""
                    SELECT c.id, c.name, c.type, c.config, c.client_pubkey,
                           c.ip_address, c.tg_id,
                           COALESCE(u.username, '') AS username,
                           COALESCE(u.sub_token, '') AS sub_token
                    FROM clients c
                    LEFT JOIN tg_users u ON u.tg_id = c.tg_id
                    WHERE c.is_active = 1
                """)

                # One Xray UUID is shared by every device of a Telegram subscription.
                # Attribute its counters to one canonical client so totals are not
                # multiplied when a user owns several active client records.
                xray_owner_by_tg_id: dict[int, int] = {}
                for client in clients:
                    tg_id = client["tg_id"]
                    if tg_id is not None and tg_id > 0:
                        current_owner = xray_owner_by_tg_id.get(tg_id)
                        if current_owner is None or client["id"] < current_owner:
                            xray_owner_by_tg_id[tg_id] = client["id"]

                hysteria_runtime_owners = _hysteria_runtime_owners(
                    clients, set(hysteria) | set(online)
                )

                for client in clients:
                    observations: list[tuple[str, int, int]] = []
                    public_ips: set[str] = set()
                    client_type = client["type"]

                    tg_id = client["tg_id"]
                    if tg_id is not None and xray_owner_by_tg_id.get(tg_id) == client["id"]:
                        for source_id, source in xray.get(tg_id, {}).get("sources", {}).items():
                            observations.append((
                                source_id,
                                int(source.get("rx_bytes", 0) or 0),
                                int(source.get("tx_bytes", 0) or 0),
                            ))

                    hysteria_runtime_ids = [
                        runtime_id for runtime_id, owner_id in hysteria_runtime_owners.items()
                        if owner_id == client["id"]
                    ]
                    if hysteria_runtime_ids:
                        matched_hysteria_traffic = False
                        for runtime_id in hysteria_runtime_ids:
                            stats = hysteria.get(runtime_id)
                            if stats is None:
                                continue
                            matched_hysteria_traffic = True
                            sources = stats.get("sources") or {
                                "hysteria:combined": {
                                    "rx_bytes": stats.get("rx_bytes", 0),
                                    "tx_bytes": stats.get("tx_bytes", 0),
                                }
                            }
                            runtime_key = hashlib.sha256(runtime_id.encode("utf-8")).hexdigest()[:16]
                            for source_id, source in sources.items():
                                observations.append((
                                    f"{source_id}:{runtime_key}",
                                    int(source.get("rx_bytes", 0) or 0),
                                    int(source.get("tx_bytes", 0) or 0),
                                ))
                        hysteria_online = any(
                            runtime_id in online for runtime_id in hysteria_runtime_ids
                        )
                        if hysteria_online or matched_hysteria_traffic:
                            runtime_states[client["id"]] = {
                                "online": hysteria_online,
                                "last_handshake": "active" if hysteria_online else "never",
                            }
                        if hysteria_online:
                            known_ip = normalize_public_ip(client["ip_address"])
                            if known_ip:
                                public_ips.add(known_ip)
                    # AWG-счётчики не зависят от того, в какую ветку клиента
                    # попал hysteria-runtime: снимаем всегда (см. helper).
                    _apply_awg_observation(
                        client, live, observations, runtime_states, public_ips,
                    )

                    for source_id, rx_bytes, tx_bytes in observations:
                        async with conn.transaction():
                            delta = await conn.fetchrow("""
                                INSERT INTO client_traffic_counters
                                    (client_id, source_id, counter_epoch, rx_checkpoint,
                                     tx_checkpoint, rx_total_bytes, tx_total_bytes, month_period,
                                     rx_month_bytes, tx_month_bytes, last_rx_delta,
                                     last_tx_delta, updated_at)
                                VALUES ($1, $2, $3, $4, $5, $4, $5, $6, $4, $5, 0, 0, NOW())
                                ON CONFLICT (client_id, source_id) DO UPDATE SET
                                    rx_total_bytes = client_traffic_counters.rx_total_bytes +
                                        CASE WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                                   OR EXCLUDED.rx_checkpoint < client_traffic_counters.rx_checkpoint
                                             THEN EXCLUDED.rx_checkpoint
                                             ELSE EXCLUDED.rx_checkpoint - client_traffic_counters.rx_checkpoint END,
                                    tx_total_bytes = client_traffic_counters.tx_total_bytes +
                                        CASE WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                                   OR EXCLUDED.tx_checkpoint < client_traffic_counters.tx_checkpoint
                                             THEN EXCLUDED.tx_checkpoint
                                             ELSE EXCLUDED.tx_checkpoint - client_traffic_counters.tx_checkpoint END,
                                    rx_month_bytes = CASE WHEN client_traffic_counters.month_period <> EXCLUDED.month_period
                                        THEN CASE WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                                       OR EXCLUDED.rx_checkpoint < client_traffic_counters.rx_checkpoint
                                             THEN EXCLUDED.rx_checkpoint
                                             ELSE EXCLUDED.rx_checkpoint - client_traffic_counters.rx_checkpoint END
                                        ELSE client_traffic_counters.rx_month_bytes +
                                             CASE WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                                       OR EXCLUDED.rx_checkpoint < client_traffic_counters.rx_checkpoint
                                                  THEN EXCLUDED.rx_checkpoint
                                                  ELSE EXCLUDED.rx_checkpoint - client_traffic_counters.rx_checkpoint END END,
                                    tx_month_bytes = CASE WHEN client_traffic_counters.month_period <> EXCLUDED.month_period
                                        THEN CASE WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                                       OR EXCLUDED.tx_checkpoint < client_traffic_counters.tx_checkpoint
                                             THEN EXCLUDED.tx_checkpoint
                                             ELSE EXCLUDED.tx_checkpoint - client_traffic_counters.tx_checkpoint END
                                        ELSE client_traffic_counters.tx_month_bytes +
                                             CASE WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                                       OR EXCLUDED.tx_checkpoint < client_traffic_counters.tx_checkpoint
                                                  THEN EXCLUDED.tx_checkpoint
                                                  ELSE EXCLUDED.tx_checkpoint - client_traffic_counters.tx_checkpoint END END,
                                    last_rx_delta = CASE
                                        WHEN client_traffic_counters.counter_epoch = EXCLUDED.counter_epoch
                                         AND EXCLUDED.rx_checkpoint >= client_traffic_counters.rx_checkpoint
                                        THEN EXCLUDED.rx_checkpoint - client_traffic_counters.rx_checkpoint
                                        ELSE 0 END,
                                    last_tx_delta = CASE
                                        WHEN client_traffic_counters.counter_epoch = EXCLUDED.counter_epoch
                                         AND EXCLUDED.tx_checkpoint >= client_traffic_counters.tx_checkpoint
                                        THEN EXCLUDED.tx_checkpoint - client_traffic_counters.tx_checkpoint
                                        ELSE 0 END,
                                    month_period = EXCLUDED.month_period,
                                    counter_epoch = EXCLUDED.counter_epoch,
                                    rx_checkpoint = EXCLUDED.rx_checkpoint,
                                    tx_checkpoint = EXCLUDED.tx_checkpoint,
                                    updated_at = CASE
                                        WHEN client_traffic_counters.counter_epoch <> EXCLUDED.counter_epoch
                                          OR client_traffic_counters.month_period <> EXCLUDED.month_period
                                          OR client_traffic_counters.rx_checkpoint <> EXCLUDED.rx_checkpoint
                                          OR client_traffic_counters.tx_checkpoint <> EXCLUDED.tx_checkpoint
                                        THEN NOW()
                                        ELSE client_traffic_counters.updated_at
                                    END
                                RETURNING last_rx_delta, last_tx_delta
                            """, client["id"], source_id, boot_id, rx_bytes, tx_bytes, month_period)
                            rx_delta = int(delta["last_rx_delta"] or 0) if delta else 0
                            tx_delta = int(delta["last_tx_delta"] or 0) if delta else 0
                            if rx_delta or tx_delta:
                                await conn.execute("""
                                    INSERT INTO traffic_usage_buckets
                                        (granularity, bucket_start, client_id, tg_id,
                                         source_id, rx_bytes, tx_bytes)
                                    SELECT grain.granularity, grain.bucket_start,
                                           $1, $2, $3, $4, $5
                                    FROM (VALUES
                                        ('minute', date_trunc('minute', NOW())),
                                        ('hour', date_trunc('hour', NOW())),
                                        ('day', date_trunc('day', NOW()))
                                    ) AS grain(granularity, bucket_start)
                                    ON CONFLICT (granularity, bucket_start, client_id, source_id)
                                    DO UPDATE SET
                                        rx_bytes = traffic_usage_buckets.rx_bytes + EXCLUDED.rx_bytes,
                                        tx_bytes = traffic_usage_buckets.tx_bytes + EXCLUDED.tx_bytes
                                """, client["id"], client["tg_id"], source_id, rx_delta, tx_delta)
                        if rx_delta or tx_delta:
                            token = client["sub_token"] or extract_hysteria_sub_token(client["config"] or "")
                            log_vpn_traffic(token, client["id"], source_id, rx_delta, tx_delta)

                    # Aggregate traffic counters stay active; VPN client IPs are not persisted.

                totals = await self._load_totals(conn)
                _merge_recent_activity(totals, runtime_states)
                _propagate_subscription_activity(clients, runtime_states)
                for client_id, state in runtime_states.items():
                    totals.setdefault(client_id, {}).update(state)
                self._current = {client_id: dict(item) for client_id, item in totals.items()}
                if snapshot_complete:
                    self.last_snapshot_at = datetime.now().astimezone()
                    self._last_snapshot_monotonic = time.monotonic()
                self._last_snapshot_succeeded = snapshot_complete
                self._has_completed_snapshot = True
                return totals

    async def current(self) -> dict[int, dict[str, Any]]:
        """Return persisted activity totals without probing VPN services."""
        if self._has_completed_snapshot or self._current:
            return {client_id: dict(item) for client_id, item in self._current.items()}
        totals = await self.totals()
        self._current = {client_id: dict(item) for client_id, item in totals.items()}
        return totals

    async def current_snapshot(
        self,
    ) -> tuple[dict[int, dict[str, Any]], bool, datetime | None]:
        if not self._has_completed_snapshot:
            totals = await self.totals()
            if not self._has_completed_snapshot:
                return totals, False, None
        return (
            {client_id: dict(item) for client_id, item in self._current.items()},
            self.has_fresh_snapshot(),
            self.last_snapshot_at,
        )

    async def totals(self) -> dict[int, dict[str, Any]]:
        async with db._pool.acquire() as conn:
            return await self._load_totals(conn)

    async def ip_history(self, client_id: int, limit: int = 50) -> list[dict[str, Any]]:
        # VPN client IP history is disabled under the no-log policy.
        return []

    async def _load_totals(self, conn) -> dict[int, dict[str, Any]]:
        rows = await conn.fetch("""
            SELECT c.id AS client_id,
                   COALESCE(t.rx_total_bytes, 0) AS rx_total_bytes,
                   COALESCE(t.tx_total_bytes, 0) AS tx_total_bytes,
                   COALESCE(m.lte_month_bytes, 0) AS lte_month_bytes,
                   '' AS last_ip,
                   t.updated_at AS last_seen_at
            FROM clients c
            LEFT JOIN (
                SELECT client_id, SUM(rx_total_bytes) AS rx_total_bytes,
                       SUM(tx_total_bytes) AS tx_total_bytes,
                       MAX(updated_at) AS updated_at
                FROM client_traffic_counters GROUP BY client_id
            ) t ON t.client_id = c.id
            LEFT JOIN (
                SELECT client_id, SUM(rx_month_bytes + tx_month_bytes) AS lte_month_bytes
                FROM client_traffic_counters
                WHERE source_id LIKE '%:lte' AND month_period = $1
                GROUP BY client_id
            ) m ON m.client_id = c.id
            WHERE c.is_active = 1
        """, lte_month_period())
        return {
            row["client_id"]: {
                "rx_bytes": int(row["rx_total_bytes"] or 0),
                "tx_bytes": int(row["tx_total_bytes"] or 0),
                "lte_month_bytes": int(row["lte_month_bytes"] or 0),
                "rx": format_bytes(row["rx_total_bytes"]),
                "tx": format_bytes(row["tx_total_bytes"]),
                "last_ip": row["last_ip"] or "",
                "last_seen_at": row["last_seen_at"],
            }
            for row in rows
        }


usage_tracker = UsageTracker()
