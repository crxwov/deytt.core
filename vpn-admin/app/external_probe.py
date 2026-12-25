"""Validated in-memory observations received from an external probe agent."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any

from fastapi import Request

from app.config import settings
from app.external_probe_settings import (
    DEFAULT_PROBE_INTERVAL_SECONDS,
    effective_stale_after,
    get_probe_interval,
)

_TARGET_ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,119}$")
_HOST = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")
_PROBE_KINDS = {"tcp", "tcp_tls", "quic_version", "subscription"}
_RESULT_STATES = {"ok", "warning", "error"}
_probe_interval_seconds = DEFAULT_PROBE_INTERVAL_SECONDS
_next_probe_history_prune = 0.0


class ProbePayloadError(ValueError):
    """A client report does not conform to the narrow probe contract."""


def overall_probe_state(rows: list[dict[str, Any]]) -> str:
    """Keep an empty first report distinct from a failed data-plane check."""
    states = {row.get("state") for row in rows}
    if "error" in states:
        return "error"
    if rows and states == {"pending"}:
        return "pending"
    if states & {"pending", "stale", "warning"}:
        return "warning"
    return "ok"


def probe_interval_seconds() -> int:
    """Return the last durable cadence loaded by a request."""
    return _probe_interval_seconds


async def refresh_probe_interval(db) -> int:
    """Load the cadence once per config/settings request and cache it in-process."""
    global _probe_interval_seconds
    _probe_interval_seconds = await get_probe_interval(db)
    return _probe_interval_seconds


def _text(value: object, *, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ProbePayloadError(f"{field} must be a string")
    value = value.strip()
    if not value or len(value) > limit:
        raise ProbePayloadError(f"invalid {field}")
    return value


def probe_subscription_token() -> str:
    """Derive a separate VPN credential from the probe bearer secret.

    The derived value is never accepted as the probe bearer token and is only
    used by the laptop's short-lived data-plane clients. Keeping derivation
    deterministic lets Xray/Hysteria synchronisation and subscription
    rendering agree without storing a second secret in the repository.
    """
    configured = settings.external_probe_token.strip()
    if not configured:
        return ""
    return hmac.new(
        configured.encode("utf-8"),
        b"deytt-external-probe-subscription-v1",
        hashlib.sha256,
    ).hexdigest()


def target_catalog() -> list[dict[str, Any]]:
    """Read the public target inventory without accepting arbitrary hosts."""
    try:
        raw_targets = json.loads(settings.external_probe_targets_json)
    except json.JSONDecodeError as exc:
        raise ProbePayloadError("invalid EXTERNAL_PROBE_TARGETS_JSON") from exc
    if not isinstance(raw_targets, list) or len(raw_targets) > 128:
        raise ProbePayloadError("probe targets must be a list of at most 128 items")

    targets: list[dict[str, Any]] = []
    known_ids: set[str] = set()
    for item in raw_targets:
        if not isinstance(item, dict):
            raise ProbePayloadError("probe target must be an object")
        target_id = _text(item.get("id"), field="target id", limit=120).lower()
        label = _text(item.get("label"), field="target label", limit=120)
        server = _text(item.get("server"), field="target server", limit=80)
        protocol = _text(item.get("protocol"), field="target protocol", limit=40)
        kind = _text(item.get("kind"), field="target kind", limit=40)
        if not _TARGET_ID.fullmatch(target_id) or target_id in known_ids:
            raise ProbePayloadError("invalid probe target")
        if kind in {"subscription", "awg"}:
            profile = _text(item.get("profile"), field="target profile", limit=240)
            if kind == "awg" and (
                not target_id.startswith(("awg15-", "awg31-"))
                or profile != target_id
            ):
                raise ProbePayloadError("invalid probe target")
            target = {
                "id": target_id,
                "label": label,
                "server": server,
                "protocol": protocol,
                "kind": kind,
                "profile": profile,
            }
        else:
            host = _text(item.get("host"), field="target host", limit=253)
            port = item.get("port")
            if (
                kind not in _PROBE_KINDS
                or not _HOST.fullmatch(host)
                or not isinstance(port, int)
                or not 1 <= port <= 65535
            ):
                raise ProbePayloadError("invalid probe target")
            target = {
                "id": target_id,
                "label": label,
                "server": server,
                "protocol": protocol,
                "host": host,
                "port": port,
                "kind": kind,
            }
        known_ids.add(target_id)
        targets.append(target)
    return targets


def token_is_valid(request: Request) -> bool:
    """Use a dedicated bearer token and fail closed when it is not configured."""
    configured = settings.external_probe_token.strip()
    authorization = request.headers.get("authorization", "")
    prefix = "Bearer "
    return bool(
        configured
        and authorization.startswith(prefix)
        and hmac.compare_digest(authorization[len(prefix) :], configured)
    )


@dataclass(frozen=True)
class ProbeObservation:
    received_at: datetime
    received_monotonic: float
    status: str
    latency_ms: int | None
    detail: str


class ExternalProbeStore:
    """Latest observations for live status; historical samples are persisted separately."""

    def __init__(self) -> None:
        self._results: dict[str, ProbeObservation] = {}
        self._sequences: dict[str, int] = {}

    def ingest(self, payload: object, targets: list[dict[str, Any]]) -> int:
        accepted, _ = self.ingest_with_samples(payload, targets)
        return accepted

    def ingest_with_samples(
        self, payload: object, targets: list[dict[str, Any]]
    ) -> tuple[int, list[dict[str, Any]]]:
        if not isinstance(payload, dict):
            raise ProbePayloadError("report must be an object")
        agent_id = _text(payload.get("agent_id"), field="agent_id", limit=80)
        sequence, results = payload.get("sequence"), payload.get("results")
        if (
            not isinstance(sequence, int)
            or sequence < 0
            or not isinstance(results, list)
            or not results
            or len(results) > len(targets)
        ):
            raise ProbePayloadError("invalid report")
        if sequence <= self._sequences.get(agent_id, -1):
            raise ProbePayloadError("stale sequence")

        target_ids, parsed = {target["id"] for target in targets}, {}
        for item in results:
            if not isinstance(item, dict):
                raise ProbePayloadError("result must be an object")
            target_id = _text(item.get("id"), field="result id", limit=120).lower()
            status = _text(item.get("status"), field="result status", limit=16)
            detail, latency_ms = (
                str(item.get("detail", "")).strip()[:160],
                item.get("latency_ms"),
            )
            if (
                target_id not in target_ids
                or target_id in parsed
                or status not in _RESULT_STATES
            ):
                raise ProbePayloadError("invalid result target or status")
            if latency_ms is not None and (
                not isinstance(latency_ms, int)
                or isinstance(latency_ms, bool)
                or not 0 <= latency_ms <= 60_000
            ):
                raise ProbePayloadError("invalid latency")
            parsed[target_id] = (status, latency_ms, detail)

        received_at, received_monotonic = datetime.now(UTC), monotonic()
        self._sequences[agent_id] = sequence
        samples = []
        for target_id, (status, latency_ms, detail) in parsed.items():
            self._results[target_id] = ProbeObservation(
                received_at, received_monotonic, status, latency_ms, detail
            )
            samples.append({
                "target_id": target_id,
                "status": status,
                "latency_ms": latency_ms,
                "observed_at": received_at,
            })
        return len(parsed), samples

    def snapshot(
        self,
        targets: list[dict[str, Any]],
        *,
        stale_after_seconds: int | None = None,
    ) -> list[dict[str, Any]]:
        now, stale_after, rows = (
            monotonic(),
            stale_after_seconds
            if stale_after_seconds is not None
            else effective_stale_after(
                probe_interval_seconds(), settings.external_probe_stale_after_seconds
            ),
            [],
        )
        for target in targets:
            observation = self._results.get(target["id"])
            if observation is None:
                state, age_seconds, latency_ms, detail, observed_at = (
                    "pending",
                    None,
                    None,
                    "ожидается первый отчёт",
                    None,
                )
            else:
                age_seconds = round(max(0, now - observation.received_monotonic), 1)
                state = observation.status if age_seconds <= stale_after else "stale"
                latency_ms, detail, observed_at = (
                    observation.latency_ms,
                    observation.detail,
                    observation.received_at.isoformat(),
                )
            rows.append(
                {
                    **target,
                    "state": state,
                    "latency_ms": latency_ms,
                    "detail": detail,
                    "age_seconds": age_seconds,
                    "observed_at": observed_at,
                }
            )
        return rows


async def persist_probe_history(db, samples: list[dict[str, Any]]) -> None:
    """Persist validated samples and prune old rows at most once per hour."""
    global _next_probe_history_prune
    if not samples:
        return

    async with db.connect() as connection:
        async with connection.transaction():
            for sample in samples:
                await connection.execute(
                    """
                    INSERT INTO external_probe_history
                        (target_id, status, latency_ms, observed_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        sample["target_id"],
                        sample["status"],
                        sample["latency_ms"],
                        sample["observed_at"],
                    ),
                )
            now = monotonic()
            if now >= _next_probe_history_prune:
                await connection.execute(
                    "DELETE FROM external_probe_history "
                    "WHERE observed_at < NOW() - INTERVAL '7 days'"
                )
                _next_probe_history_prune = now + 3600


async def probe_history_summary(db) -> dict[str, dict[str, Any]]:
    """Return three-hour latency percentiles, jitter, and failures per target."""
    async with db.connect() as connection:
        cursor = await connection.execute(
            """
            WITH ordered AS (
                SELECT target_id, status, latency_ms,
                       LAG(latency_ms) OVER (
                           PARTITION BY target_id ORDER BY observed_at
                       ) AS previous_latency_ms
                FROM external_probe_history
                WHERE observed_at >= NOW() - INTERVAL '3 hours'
            )
            SELECT target_id,
                   COUNT(*),
                   COUNT(*) FILTER (WHERE status = 'error'),
                   COUNT(*) FILTER (WHERE status = 'warning'),
                   (percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms)
                       FILTER (WHERE status = 'ok' AND latency_ms IS NOT NULL))::float8,
                   (percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
                       FILTER (WHERE status = 'ok' AND latency_ms IS NOT NULL))::float8,
                   (AVG(ABS(latency_ms - previous_latency_ms))
                       FILTER (WHERE status = 'ok' AND latency_ms IS NOT NULL
                               AND previous_latency_ms IS NOT NULL))::float8
            FROM ordered
            GROUP BY target_id
            """
        )
        rows = await cursor.fetchall()

    result = {}
    for row in rows:
        result[str(row[0])] = {
            "history_samples_3h": int(row[1]),
            "history_failures_3h": int(row[2]),
            "history_warnings_3h": int(row[3]),
            "latency_p50_3h_ms": round(row[4], 1) if row[4] is not None else None,
            "latency_p95_3h_ms": round(row[5], 1) if row[5] is not None else None,
            "latency_jitter_3h_ms": round(row[6], 1) if row[6] is not None else None,
        }
    return result


async def probe_latency_buckets(db, *, bucket_seconds: int = 300) -> list[dict[str, Any]]:
    """Fleet p50/p95 latency buckets for the last three hours.

    Bucket 0 is the most recent bucket; buckets without ok samples simply have
    no row, so the client can render gaps without guessing a fill value.
    """
    async with db.connect() as connection:
        cursor = await connection.execute(
            """
            WITH ok_samples AS (
                SELECT observed_at, latency_ms FROM external_probe_history
                WHERE status = 'ok' AND latency_ms IS NOT NULL
                  AND observed_at >= NOW() - INTERVAL '3 hours'
            )
            SELECT (floor(extract(epoch FROM (NOW() - observed_at)) / $1))::int AS bucket,
                   (percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms))::float8,
                   (percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms))::float8
            FROM ok_samples
            GROUP BY 1
            ORDER BY 1
            """,
            [bucket_seconds],
        )
        rows = await cursor.fetchall()
    return [
        {
            "bucket": int(row[0]),
            "median_ms": round(float(row[1])),
            "p95_ms": round(float(row[2])),
        }
        for row in rows
    ]


async def probe_target_latency_buckets(
    db, *, bucket_seconds: int = 300
) -> dict[str, list[dict[str, Any]]]:
    """Return per-target p50/p95 buckets for the last three hours."""
    async with db.connect() as connection:
        cursor = await connection.execute(
            """
            SELECT target_id,
                   (floor(extract(epoch FROM (NOW() - observed_at)) / $1))::int AS bucket,
                   (percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms))::float8,
                   (percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms))::float8
            FROM external_probe_history
            WHERE status = 'ok' AND latency_ms IS NOT NULL
              AND observed_at >= NOW() - INTERVAL '3 hours'
            GROUP BY target_id, 2
            ORDER BY target_id, 2
            """,
            [bucket_seconds],
        )
        rows = await cursor.fetchall()

    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        result.setdefault(str(row[0]), []).append(
            {
                "bucket": int(row[1]),
                "median_ms": round(float(row[2])),
                "p95_ms": round(float(row[3])),
            }
        )
    return result


async def probe_target_strips(db, *, bucket_seconds: int = 300) -> dict[str, dict[int, int]]:
    """Per-target 5-minute availability buckets for the last 3 hours.

    Codes: 0 — no samples in the bucket, 1 — all samples ok, 2 — at least one
    error or warning. The client renders these as uptime strips.
    """
    async with db.connect() as connection:
        cursor = await connection.execute(
            """
            WITH buckets AS (
                SELECT target_id,
                       (floor(extract(epoch FROM (NOW() - observed_at)) / $1))::int AS bucket,
                       count(*) FILTER (WHERE status = 'ok') AS ok_n,
                       count(*) FILTER (WHERE status <> 'ok') AS err_n
                FROM external_probe_history
                WHERE observed_at >= NOW() - INTERVAL '3 hours'
                GROUP BY 1, 2
            )
            SELECT target_id, bucket,
                   CASE WHEN err_n > 0 THEN 2 WHEN ok_n > 0 THEN 1 ELSE 0 END AS code
            FROM buckets
            ORDER BY target_id, bucket
            """,
            [bucket_seconds],
        )
        rows = await cursor.fetchall()
    strips: dict[str, dict[int, int]] = {}
    for target_id, bucket, code in rows:
        strips.setdefault(str(target_id), {})[int(bucket)] = int(code)
    return strips


probe_store = ExternalProbeStore()
