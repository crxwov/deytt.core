"""Durable and bounded settings shared by the admin UI and probe laptop."""

from __future__ import annotations

from typing import Any

from app.logging_config import get_logger

logger = get_logger(__name__)

PROBE_INTERVAL_KEY = "external_probe_interval_seconds"
DEFAULT_PROBE_INTERVAL_SECONDS = 30
MIN_PROBE_INTERVAL_SECONDS = 15
MAX_PROBE_INTERVAL_SECONDS = 60


def clamp_probe_interval(value: Any) -> int:
    """Return a safe whole-second cadence or raise for malformed input."""
    if isinstance(value, bool):
        raise ValueError("интервал должен быть целым числом секунд")
    try:
        interval = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("интервал должен быть целым числом секунд") from exc
    if not MIN_PROBE_INTERVAL_SECONDS <= interval <= MAX_PROBE_INTERVAL_SECONDS:
        raise ValueError(
            f"интервал должен быть от {MIN_PROBE_INTERVAL_SECONDS} до "
            f"{MAX_PROBE_INTERVAL_SECONDS} секунд"
        )
    return interval


async def get_probe_interval(db) -> int:
    """Read the setting, failing closed to the sustainable default."""
    try:
        async with db.connect() as connection:
            row = await (
                await connection.execute(
                    "SELECT setting_value FROM runtime_settings WHERE setting_key=?",
                    (PROBE_INTERVAL_KEY,),
                )
            ).fetchone()
        return clamp_probe_interval(row[0]) if row else DEFAULT_PROBE_INTERVAL_SECONDS
    except Exception as exc:  # noqa: BLE001 - a monitor must keep serving on a stale DB
        logger.warning("[EXTERNAL PROBE] interval read failed: %s", type(exc).__name__)
        return DEFAULT_PROBE_INTERVAL_SECONDS


async def set_probe_interval(db, value: Any) -> int:
    """Persist a validated cadence and return the normalized value."""
    interval = clamp_probe_interval(value)
    async with db.connect() as connection:
        await connection.execute(
            "INSERT INTO runtime_settings (setting_key, setting_value) VALUES (?, ?) "
            "ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value, "
            "updated_at=NOW()",
            (PROBE_INTERVAL_KEY, str(interval)),
        )
        await connection.commit()
    return interval


def effective_stale_after(interval: int, configured: int) -> int:
    """Allow two missed cycles plus a small scheduling cushion."""
    return max(int(configured), int(interval) * 2 + 3)
