"""Shared editable price grid for the bot, Mini App and admin editor."""

from __future__ import annotations

import json

from app.tariff_catalog import (
    CUSTOM_DEVICE_PRICES,
    CUSTOM_MAX_DEVICES,
    PRESET_BY_DEVICES,
    PRESET_ORDER,
    PRESET_TARIFFS,
)

ANCHORS = PRESET_BY_DEVICES
PRICE_LIMIT = 1_000_000
CATALOG_SCHEMA_VERSION = 2
_LEGACY_PRESETS = ("start", "plus", "pro", "ultra")
_LEGACY_ANCHORS = {1: "start", 3: "plus", 5: "pro", 10: "ultra"}


def default_catalog() -> dict:
    return {
        "presets": {
            code: {
                "rubles": PRESET_TARIFFS[code].price_rub,
                "stars": PRESET_TARIFFS[code].price_stars,
            }
            for code in PRESET_ORDER
        },
        "custom": {
            str(devices): dict(CUSTOM_DEVICE_PRICES[devices])
            for devices in range(1, CUSTOM_MAX_DEVICES + 1)
        },
    }


def validate_catalog(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != {"presets", "custom"}:
        raise ValueError("invalid catalog")
    presets, custom = value["presets"], value["custom"]
    if not isinstance(presets, dict) or set(presets) != set(PRESET_ORDER):
        raise ValueError("invalid presets")
    if not isinstance(custom, dict) or set(custom) != {
        str(i) for i in range(1, CUSTOM_MAX_DEVICES + 1)
    }:
        raise ValueError("invalid custom prices")

    result = {"presets": {}, "custom": {}}
    for key, source in (
        [(code, presets[code]) for code in PRESET_ORDER]
        + [(str(devices), custom[str(devices)]) for devices in range(1, CUSTOM_MAX_DEVICES + 1)]
    ):
        if not isinstance(source, dict) or set(source) != {"rubles", "stars"}:
            raise ValueError("invalid price row")
        row = {}
        for currency in ("rubles", "stars"):
            amount = source[currency]
            if type(amount) is not int or not 1 <= amount <= PRICE_LIMIT:
                raise ValueError("prices must be positive whole numbers")
            row[currency] = amount
        target = result["presets"] if key in PRESET_ORDER else result["custom"]
        target[key] = row

    for devices, code in ANCHORS.items():
        if result["custom"][str(devices)] != result["presets"][code]:
            raise ValueError("custom anchor prices must match preset prices")
    for currency in ("rubles", "stars"):
        values = [
            result["custom"][str(devices)][currency]
            for devices in range(1, CUSTOM_MAX_DEVICES + 1)
        ]
        if values != sorted(values):
            raise ValueError("custom prices must not decrease by device count")
    return result


def _validate_legacy_catalog(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != {"presets", "custom"}:
        raise ValueError("unknown legacy catalog")
    presets, custom = value["presets"], value["custom"]
    if not isinstance(presets, dict) or set(presets) != set(_LEGACY_PRESETS):
        raise ValueError("unknown legacy presets")
    if not isinstance(custom, dict) or set(custom) != {str(i) for i in range(1, 11)}:
        raise ValueError("unknown legacy custom prices")
    for row in [*presets.values(), *custom.values()]:
        if (
            not isinstance(row, dict) or set(row) != {"rubles", "stars"}
            or any(type(row[currency]) is not int or not 1 <= row[currency] <= PRICE_LIMIT
                   for currency in ("rubles", "stars"))
        ):
            raise ValueError("invalid legacy price row")
    for devices, code in _LEGACY_ANCHORS.items():
        if custom[str(devices)] != presets[code]:
            raise ValueError("invalid legacy price anchors")
    for currency in ("rubles", "stars"):
        values = [custom[str(devices)][currency] for devices in range(1, 11)]
        if values != sorted(values):
            raise ValueError("invalid legacy price order")
    return value


async def load_catalog() -> dict | None:
    from app.database import db

    if db._pool is None:
        return None
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT prices, revision, updated_at, schema_version "
            "FROM tariff_price_catalog WHERE singleton=TRUE"
        )
    if not row:
        return None
    if int(row["schema_version"]) != CATALOG_SCHEMA_VERSION:
        raise ValueError("unsupported tariff catalog schema version")
    prices = row["prices"]
    if isinstance(prices, str):
        prices = json.loads(prices)
    return {
        "prices": validate_catalog(prices),
        "revision": int(row["revision"]),
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


async def save_catalog(prices: dict, revision: int) -> int | None:
    from app.database import db

    prices = validate_catalog(prices)
    if db._pool is None:
        raise RuntimeError("tariff price catalog database is unavailable")
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE tariff_price_catalog SET prices=$1::jsonb, revision=revision+1, "
            "updated_at=NOW() WHERE singleton=TRUE AND schema_version=$3 "
            "AND revision=$2 RETURNING revision",
            json.dumps(prices, separators=(",", ":")), revision,
            CATALOG_SCHEMA_VERSION,
        )
    return int(row["revision"]) if row else None
