"""Administrator identity, audit, and durable operation records."""


async def apply(conn) -> None:
    await conn.execute(
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_seen_at "
        "TIMESTAMPTZ NOT NULL DEFAULT NOW()"
    )
    await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS admin_role VARCHAR(24)")
    await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_secret_enc TEXT")
    await conn.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE"
    )
    await conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS mfa_last_counter BIGINT")
    await conn.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_codes TEXT NOT NULL DEFAULT '[]'"
    )
    await conn.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE"
    )
    await conn.execute(
        "UPDATE users SET admin_role='owner' WHERE is_admin=1 AND admin_role IS NULL"
    )
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS admin_audit_events (
            id BIGSERIAL PRIMARY KEY,
            event_type VARCHAR(48) NOT NULL,
            actor_user_id INTEGER,
            actor_role VARCHAR(24),
            method VARCHAR(8),
            route VARCHAR(255),
            status_code SMALLINT,
            client_ip VARCHAR(64),
            created_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
    """)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_audit_created "
        "ON admin_audit_events(created_at DESC)"
    )
    await conn.execute("""
        CREATE OR REPLACE FUNCTION prevent_admin_audit_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'admin audit events are append-only';
        END;
        $$ LANGUAGE plpgsql
    """)
    await conn.execute("DROP TRIGGER IF EXISTS admin_audit_immutable ON admin_audit_events")
    await conn.execute("""
        CREATE TRIGGER admin_audit_immutable
        BEFORE UPDATE OR DELETE ON admin_audit_events
        FOR EACH ROW EXECUTE FUNCTION prevent_admin_audit_mutation()
    """)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS admin_jobs (
            id VARCHAR(64) PRIMARY KEY,
            job_type VARCHAR(48) NOT NULL,
            actor_user_id INTEGER,
            server_id BIGINT,
            status VARCHAR(24) NOT NULL,
            step VARCHAR(160) NOT NULL DEFAULT '',
            progress SMALLINT NOT NULL DEFAULT 0,
            messages TEXT NOT NULL DEFAULT '[]',
            error TEXT NOT NULL DEFAULT '',
            result TEXT NOT NULL DEFAULT '{}',
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP NOT NULL DEFAULT NOW()
        )
    """)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_jobs_updated "
        "ON admin_jobs(updated_at DESC)"
    )
    await conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_admin_jobs_one_active_provision "
        "ON admin_jobs(job_type) WHERE status IN ('queued', 'running')"
    )
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS admin_trusted_devices (
            id BIGSERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_token_hash VARCHAR(64) NOT NULL UNIQUE,
            device_label VARCHAR(128) NOT NULL DEFAULT '',
            user_agent VARCHAR(512) NOT NULL DEFAULT '',
            last_ip VARCHAR(64) NOT NULL DEFAULT '',
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            last_used_at TIMESTAMP NOT NULL DEFAULT NOW(),
            is_active BOOLEAN NOT NULL DEFAULT TRUE
        )
    """)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_trusted_devices_user "
        "ON admin_trusted_devices(user_id)"
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_admin_trusted_devices_hash "
        "ON admin_trusted_devices(device_token_hash)"
    )
