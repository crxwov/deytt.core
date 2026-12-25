"""Public, bearer-protected intake for the external probe agent."""

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from app.external_probe import (
    ProbePayloadError,
    overall_probe_state,
    persist_probe_history,
    probe_history_summary,
    probe_interval_seconds,
    probe_latency_buckets,
    probe_target_latency_buckets,
    probe_store,
    probe_subscription_token,
    probe_target_strips,
    refresh_probe_interval,
    target_catalog,
    token_is_valid,
)
from app.database import db
from app.config import settings
from app.logging_config import get_logger

logger = get_logger(__name__)
_MAX_REPORT_BYTES = 64 * 1024


def _authorized(request: Request):
    return (
        None
        if token_is_valid(request)
        else JSONResponse({"error": "unauthorized"}, status_code=401)
    )


def register(app) -> None:
    @app.get("/api/external-probe/config")
    async def external_probe_config(request: Request):
        if error := _authorized(request):
            return error
        try:
            subscription_token = probe_subscription_token()
            if not subscription_token:
                raise ProbePayloadError("probe subscription is not configured")
            interval_seconds = await refresh_probe_interval(db)
            base = f"https://{settings.happ_auto_pick_host.strip()}"
            return {
                "version": 2,
                "interval_seconds": interval_seconds,
                # The routing/subscription payload rarely changes. The probe
                # agent should not redownload all routes every few seconds.
                "config_refresh_seconds": 300,
                "subscription_url": (
                    f"{base}/sub/token/{subscription_token}?format=text"
                ),
                "targets": target_catalog(),
            }
        except ProbePayloadError:
            logger.error("[EXTERNAL PROBE] invalid target configuration")
            return JSONResponse(
                {"error": "probe targets are not configured"}, status_code=503
            )

    @app.get("/api/external-probe/status")
    async def external_probe_status(request: Request):
        """Read-only snapshot for the probe agent's own TTY dashboard."""
        if error := _authorized(request):
            return error
        try:
            rows = probe_store.snapshot(target_catalog())
        except ProbePayloadError:
            return JSONResponse(
                {"error": "probe targets are not configured"}, status_code=503
            )
        history_available = True
        try:
            history = await probe_history_summary(db)
        except Exception as exc:  # noqa: BLE001 - live status remains available without history
            history_available = False
            logger.warning(
                "[EXTERNAL PROBE] status history query failed: %s", type(exc).__name__
            )
            history = {}
        buckets: list[dict[str, Any]] = []
        target_spark: dict[str, list[dict[str, Any]]] = {}
        strips: dict[str, Any] = {}
        if history_available:
            try:
                buckets = await probe_latency_buckets(db)
                target_spark = await probe_target_latency_buckets(db)
                strip_map = await probe_target_strips(db)
                # JSON не сохраняет int-ключи; отдаём пары [bucket, code].
                strips = {
                    target_id: sorted(pair.items()) for target_id, pair in strip_map.items()
                }
            except Exception as exc:  # noqa: BLE001 - sparkline is cosmetic
                logger.warning(
                    "[EXTERNAL PROBE] status buckets query failed: %s",
                    type(exc).__name__,
                )
        for row in rows:
            stats = history.get(row["id"], {})
            row["samples_3h"] = stats.get("history_samples_3h", 0)
            row["failures_3h"] = stats.get("history_failures_3h", 0)
            row["warnings_3h"] = stats.get("history_warnings_3h", 0)
            row["latency_p50_3h_ms"] = stats.get("latency_p50_3h_ms")
            row["latency_p95_3h_ms"] = stats.get("latency_p95_3h_ms")
            row["latency_jitter_3h_ms"] = stats.get("latency_jitter_3h_ms")
        return JSONResponse(
            {
                "version": 1,
                "overall": overall_probe_state(rows),
                "interval_seconds": probe_interval_seconds(),
                "targets": target_catalog(),
                "rows": rows,
                "spark": buckets,
                "target_spark": target_spark,
                "strips": strips,
                "history_available": history_available,
                "history_window": "3h",
            }
        )

    @app.post("/api/external-probe/report")
    async def external_probe_report(request: Request):
        if error := _authorized(request):
            return error
        try:
            if int(request.headers.get("content-length", "0") or 0) > _MAX_REPORT_BYTES:
                raise ProbePayloadError("report too large")
            accepted, samples = probe_store.ingest_with_samples(
                await request.json(), target_catalog()
            )
        except (ProbePayloadError, ValueError):
            return JSONResponse({"error": "invalid probe report"}, status_code=400)
        history_saved = True
        try:
            await persist_probe_history(db, samples)
        except Exception as exc:  # noqa: BLE001 - live probes must continue during DB trouble
            history_saved = False
            logger.warning(
                "[EXTERNAL PROBE] history write failed: %s", type(exc).__name__
            )
        return {"accepted": accepted, "history_saved": history_saved}
