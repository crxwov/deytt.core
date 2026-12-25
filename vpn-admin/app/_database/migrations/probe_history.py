"""Bounded history for external tunnel latency and availability samples."""


async def apply(conn) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS external_probe_history (
            observed_at TIMESTAMPTZ NOT NULL,
            target_id VARCHAR(120) NOT NULL,
            status VARCHAR(16) NOT NULL CHECK (status IN ('ok', 'warning', 'error')),
            latency_ms INTEGER CHECK (latency_ms IS NULL OR latency_ms >= 0)
        )
    """)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_external_probe_history_time "
        "ON external_probe_history(observed_at)"
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_external_probe_history_target_time "
        "ON external_probe_history(target_id, observed_at DESC)"
    )
    # Replace the previous one-second default/setting with a sustainable cadence.
    await conn.execute("""
        UPDATE runtime_settings
        SET setting_value = '30', updated_at = NOW()
        WHERE setting_key = 'external_probe_interval_seconds'
          AND setting_value IN (
              '1', '2', '3', '4', '5', '6', '7',
              '8', '9', '10', '11', '12', '13', '14'
          )
    """)
