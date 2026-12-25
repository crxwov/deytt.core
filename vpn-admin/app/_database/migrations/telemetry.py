"""Bounded traffic history and allowlisted client failure events."""


async def apply(conn) -> None:
    await conn.execute("""
        ALTER TABLE client_traffic_counters
        ADD COLUMN IF NOT EXISTS last_rx_delta BIGINT NOT NULL DEFAULT 0
    """)
    await conn.execute("""
        ALTER TABLE client_traffic_counters
        ADD COLUMN IF NOT EXISTS last_tx_delta BIGINT NOT NULL DEFAULT 0
    """)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS traffic_usage_buckets (
            granularity VARCHAR(8) NOT NULL CHECK (granularity IN ('minute', 'hour', 'day')),
            bucket_start TIMESTAMPTZ NOT NULL,
            client_id INTEGER NOT NULL,
            tg_id BIGINT REFERENCES tg_users(tg_id) ON DELETE CASCADE,
            source_id VARCHAR(100) NOT NULL,
            rx_bytes BIGINT NOT NULL DEFAULT 0 CHECK (rx_bytes >= 0),
            tx_bytes BIGINT NOT NULL DEFAULT 0 CHECK (tx_bytes >= 0),
            PRIMARY KEY (granularity, bucket_start, client_id, source_id)
        )
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_traffic_usage_client_period
        ON traffic_usage_buckets (tg_id, granularity, bucket_start DESC)
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_traffic_usage_retention
        ON traffic_usage_buckets (granularity, bucket_start)
    """)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS app_client_events (
            tg_id BIGINT NOT NULL REFERENCES tg_users(tg_id) ON DELETE CASCADE,
            event_id UUID NOT NULL,
            schema_version SMALLINT NOT NULL CHECK (schema_version = 1),
            platform VARCHAR(8) NOT NULL CHECK (platform IN ('android', 'windows')),
            app_version VARCHAR(32) NOT NULL,
            error_code VARCHAR(48) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tg_id, event_id)
        )
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_app_client_events_period
        ON app_client_events (created_at DESC, platform, app_version, error_code)
    """)
