"""Payment audit fields and immutable checkout quotes."""


async def apply(conn) -> None:
    await conn.execute(
        "CREATE TABLE IF NOT EXISTS checkout_quotes ("
        "quote_id VARCHAR(32) PRIMARY KEY, tg_id BIGINT NOT NULL, "
        "provider VARCHAR(16) NOT NULL CHECK (provider IN ('stars', 'platega')), "
        "purchase_code VARCHAR(160) NOT NULL, purchase_snapshot JSONB NOT NULL, "
        "created_at TIMESTAMP NOT NULL DEFAULT NOW())"
    )
    await conn.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS paid_amount NUMERIC(18,2)")
    await conn.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS currency VARCHAR(3)")
    await conn.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS checkout_quote_id VARCHAR(32)")
    await conn.execute(
        "ALTER TABLE payments ADD COLUMN IF NOT EXISTS entitlement_status "
        "VARCHAR(24) NOT NULL DEFAULT 'unknown'"
    )
    await conn.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS entitlement_issue VARCHAR(48)")
