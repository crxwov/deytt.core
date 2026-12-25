"""Owner-editable tariff prices shared with the bot process."""

import json

from app.tariff_prices import (
    CATALOG_SCHEMA_VERSION,
    _validate_legacy_catalog,
    default_catalog,
    validate_catalog,
)


def _as_json(value):
    return json.loads(value) if isinstance(value, str) else value


async def apply(conn) -> None:
    await conn.execute(
        "CREATE TABLE IF NOT EXISTS tariff_price_catalog ("
        "singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton), "
        "prices JSONB NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0), "
        "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), "
        f"schema_version SMALLINT NOT NULL DEFAULT {CATALOG_SCHEMA_VERSION}, "
        "previous_prices JSONB, previous_revision INTEGER)"
    )
    # Existing rows are v1; fresh tables already default new rows to v2.
    await conn.execute(
        "ALTER TABLE tariff_price_catalog ADD COLUMN IF NOT EXISTS "
        "schema_version SMALLINT NOT NULL DEFAULT 1"
    )
    await conn.execute(
        "ALTER TABLE tariff_price_catalog ADD COLUMN IF NOT EXISTS previous_prices JSONB"
    )
    await conn.execute(
        "ALTER TABLE tariff_price_catalog ADD COLUMN IF NOT EXISTS previous_revision INTEGER"
    )

    async with conn.transaction():
        await conn.execute("LOCK TABLE tariff_price_catalog IN EXCLUSIVE MODE")
        await conn.execute(
            "INSERT INTO tariff_price_catalog (singleton, prices, schema_version) "
            "VALUES (TRUE, $1::jsonb, $2) ON CONFLICT (singleton) DO NOTHING",
            json.dumps(default_catalog(), separators=(",", ":")), CATALOG_SCHEMA_VERSION,
        )
        row = await conn.fetchrow(
            "SELECT prices, revision, schema_version, previous_prices "
            "FROM tariff_price_catalog WHERE singleton=TRUE FOR UPDATE"
        )
        if not row:
            raise RuntimeError("tariff price catalog row was not initialized")

        version = int(row["schema_version"])
        prices = _as_json(row["prices"])
        if version == CATALOG_SCHEMA_VERSION:
            validate_catalog(prices)
            return
        if version != 1:
            raise ValueError(f"unsupported tariff catalog schema version: {version}")
        _validate_legacy_catalog(prices)
        if row["previous_prices"] is not None:
            raise ValueError("legacy tariff catalog already has a rollback value")

        migrated = default_catalog()
        updated = await conn.fetchrow(
            "UPDATE tariff_price_catalog SET previous_prices=prices, "
            "previous_revision=revision, prices=$1::jsonb, revision=revision+1, "
            "schema_version=$2, updated_at=NOW() WHERE singleton=TRUE "
            "AND schema_version=$3 AND revision=$4 RETURNING revision",
            json.dumps(migrated, separators=(",", ":")), CATALOG_SCHEMA_VERSION,
            version, int(row["revision"]),
        )
        if not updated:
            raise RuntimeError("tariff price catalog changed during migration")
        await conn.execute(
            "UPDATE promo_codes SET reward_tariff_code='family' "
            "WHERE reward_tariff_code='ultra' AND reward_type IN ('tariff', 'trial_discount')"
        )
