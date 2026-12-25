"""Persistent per-HWID subscription blocks; shared VPN credentials are unchanged."""


async def apply(conn) -> None:
    await conn.execute(
        "ALTER TABLE happ_devices ADD COLUMN IF NOT EXISTS blocked_at TIMESTAMPTZ"
    )

    # One mobile and one desktop installation, independent of Happ slots.
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS deytt_app_devices (
            tg_id BIGINT NOT NULL REFERENCES tg_users(tg_id) ON DELETE CASCADE,
            device_class VARCHAR(16) NOT NULL CHECK (device_class IN ('mobile', 'desktop')),
            hwid VARCHAR(64) NOT NULL,
            device_os VARCHAR(64) NOT NULL DEFAULT '',
            os_version VARCHAR(64) NOT NULL DEFAULT '',
            device_model VARCHAR(160) NOT NULL DEFAULT '',
            user_agent VARCHAR(255) NOT NULL DEFAULT '',
            first_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            blocked_at TIMESTAMPTZ,
            session_token_hash VARCHAR(64),
            PRIMARY KEY (tg_id, device_class)
        )
    """)
    # Preserve legacy identities, timestamps and explicit blocks atomically.
    await conn.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_attribute
                WHERE attrelid='deytt_app_devices'::regclass
                  AND attname='device_class' AND NOT attisdropped
            ) THEN
                ALTER TABLE deytt_app_devices ADD COLUMN device_class VARCHAR(16);
                UPDATE deytt_app_devices SET device_class=CASE
                    WHEN LOWER(device_os) IN ('windows', 'linux', 'macos', 'mac os', 'osx')
                         OR (device_os='' AND user_agent ILIKE '%Windows%')
                    THEN 'desktop' ELSE 'mobile' END;
                ALTER TABLE deytt_app_devices ALTER COLUMN device_class SET NOT NULL;
                ALTER TABLE deytt_app_devices ADD CHECK (device_class IN ('mobile', 'desktop'));
                ALTER TABLE deytt_app_devices DROP CONSTRAINT deytt_app_devices_pkey;
                ALTER TABLE deytt_app_devices ADD PRIMARY KEY (tg_id, device_class);
            END IF;
        END $$
    """)
    await conn.execute("""
        ALTER TABLE deytt_app_devices ADD COLUMN IF NOT EXISTS session_token_hash VARCHAR(64)
    """)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS deytt_app_known_devices (
            tg_id BIGINT NOT NULL REFERENCES tg_users(tg_id) ON DELETE CASCADE,
            device_class VARCHAR(16) NOT NULL CHECK (device_class IN ('mobile', 'desktop')),
            hwid VARCHAR(64) NOT NULL,
            device_model VARCHAR(160) NOT NULL DEFAULT '',
            device_os VARCHAR(64) NOT NULL DEFAULT '',
            first_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (tg_id, device_class, hwid)
        )
    """)
    await conn.execute("""
        INSERT INTO deytt_app_known_devices (tg_id, device_class, hwid, device_model, device_os, first_seen, last_seen)
        SELECT tg_id, device_class, hwid, device_model, device_os, first_seen, last_seen
        FROM deytt_app_devices
        ON CONFLICT (tg_id, device_class, hwid) DO NOTHING
    """)
