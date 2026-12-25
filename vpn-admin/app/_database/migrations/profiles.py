"""Профили обфускации, счётчики трафика, сессии кабинета, индексы, дубли IP."""

import hashlib

from app._database.shared import logger


async def apply(conn) -> None:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS obfuscation_profiles (
                id SERIAL PRIMARY KEY,
                protocol VARCHAR(20) NOT NULL CHECK (protocol IN ('hysteria2', 'amneziawg')),
                name VARCHAR(50) NOT NULL UNIQUE,
                display_name VARCHAR(100) NOT NULL,
                description TEXT DEFAULT '',
                config_json TEXT NOT NULL,
                port INTEGER NOT NULL,
                is_active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS client_traffic_counters (
                client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                source_id VARCHAR(100) NOT NULL,
                counter_epoch VARCHAR(100) NOT NULL,
                rx_checkpoint BIGINT NOT NULL DEFAULT 0 CHECK (rx_checkpoint >= 0),
                tx_checkpoint BIGINT NOT NULL DEFAULT 0 CHECK (tx_checkpoint >= 0),
                rx_total_bytes BIGINT NOT NULL DEFAULT 0 CHECK (rx_total_bytes >= 0),
                tx_total_bytes BIGINT NOT NULL DEFAULT 0 CHECK (tx_total_bytes >= 0),
                month_period VARCHAR(7) NOT NULL DEFAULT '1970-01',
                rx_month_bytes BIGINT NOT NULL DEFAULT 0 CHECK (rx_month_bytes >= 0),
                tx_month_bytes BIGINT NOT NULL DEFAULT 0 CHECK (tx_month_bytes >= 0),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                PRIMARY KEY (client_id, source_id)
            );

            CREATE TABLE IF NOT EXISTS client_ip_history (
                id BIGSERIAL PRIMARY KEY,
                client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                ip_address VARCHAR(64) NOT NULL,
                first_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
                last_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
                observation_count BIGINT NOT NULL DEFAULT 1,
                UNIQUE (client_id, ip_address)
            );
        """)
        await conn.execute("ALTER TABLE client_traffic_counters ADD COLUMN IF NOT EXISTS month_period VARCHAR(7) NOT NULL DEFAULT '1970-01'")
        await conn.execute("ALTER TABLE client_traffic_counters ADD COLUMN IF NOT EXISTS rx_month_bytes BIGINT NOT NULL DEFAULT 0")
        await conn.execute("ALTER TABLE client_traffic_counters ADD COLUMN IF NOT EXISTS tx_month_bytes BIGINT NOT NULL DEFAULT 0")
        await conn.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS last_bot_message_id BIGINT"
        )
        await conn.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_expires_at TIMESTAMP")
        await conn.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS trial_used_at TIMESTAMP")
        await conn.execute("ALTER TABLE marketing_clicks ADD COLUMN IF NOT EXISTS event_type VARCHAR(24) DEFAULT 'telegram_click'")

        await conn.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS "
            "subscription_bonus_devices SMALLINT NOT NULL DEFAULT 0 CHECK (subscription_bonus_devices >= 0)"
        )

        # Сессии веб-кабинета (Mini App deytt.space/tg): храним только
        # SHA-256 токена, чтобы дамп таблицы не давал готовых сессий.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tg_app_sessions (
                token_hash VARCHAR(64) PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                auth_date INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT NOW(),
                expires_at TIMESTAMP NOT NULL,
                auth_method VARCHAR(16) NOT NULL DEFAULT 'telegram'
            );
        """)
        await conn.execute(
            "ALTER TABLE tg_app_sessions ADD COLUMN IF NOT EXISTS "
            "auth_method VARCHAR(16) NOT NULL DEFAULT 'telegram'"
        )
        # Зеркало таблицы из uebot/_database/core.py: кабинет сверяет
        # обязательный канал через те же закэшированные проверки.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS channel_membership_checks (
                tg_id BIGINT PRIMARY KEY,
                is_member BOOLEAN NOT NULL,
                checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_app_sessions_tg_id "
            "ON tg_app_sessions(tg_id)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_app_sessions_expiry "
            "ON tg_app_sessions(expires_at)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_obf_profiles_protocol ON obfuscation_profiles(protocol)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_obf_profiles_active ON obfuscation_profiles(is_active)"
        )

        duplicate_ip_groups = await conn.fetchval("""
            SELECT COUNT(*) FROM (
                SELECT ip_address
                FROM clients
                WHERE is_active = 1 AND ip_address IS NOT NULL AND ip_address <> ''
                GROUP BY ip_address
                HAVING COUNT(*) > 1
            ) duplicates
        """)
        if duplicate_ip_groups == 0:
            await conn.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_active_ip_unique
                ON clients(ip_address)
                WHERE is_active = 1 AND ip_address IS NOT NULL AND ip_address <> ''
            """)
        else:
            logger.error(
                "[DB MIGRATION] Found %d duplicate active AWG IP group(s); "
                "unique index was not created. Resolve duplicates before deployment.",
                duplicate_ip_groups,
            )

        await conn.execute("ALTER TABLE tg_users ALTER COLUMN auth_hash TYPE VARCHAR(80)")
        # asyncpg connections expose fetch; keep the migration compatible with
        # the minimal connection doubles used by startup tests.
        if hasattr(conn, "fetch"):
            legacy_rows = await conn.fetch(
                "SELECT tg_id, auth_hash FROM tg_users "
                "WHERE auth_hash IS NOT NULL AND auth_hash NOT LIKE 'sha256$%'"
            )
            for row in legacy_rows:
                digest = "sha256$" + hashlib.sha256(
                    str(row["auth_hash"]).strip().lower().encode("utf-8")
                ).hexdigest()
                await conn.execute(
                    "UPDATE tg_users SET auth_hash=$1 WHERE tg_id=$2 AND auth_hash=$3",
                    digest, row["tg_id"], row["auth_hash"],
                )

        for statement in (
            "ALTER TABLE payments ADD COLUMN IF NOT EXISTS reversed_at TIMESTAMP",
            "CREATE INDEX IF NOT EXISTS idx_clients_tg_id_active ON clients(tg_id, is_active)",
            "CREATE INDEX IF NOT EXISTS idx_clients_type_active ON clients(type, is_active)",
            "CREATE INDEX IF NOT EXISTS idx_tg_users_auth_hash ON tg_users(auth_hash) WHERE auth_hash IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS idx_tg_users_sub_token ON tg_users(sub_token) WHERE sub_token IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS idx_user_actions_tg_time ON user_actions(tg_id, timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_tickets_tg_status ON tickets(tg_id, status)",
            "CREATE INDEX IF NOT EXISTS idx_promo_codes_active ON promo_codes(is_active)",
            "CREATE INDEX IF NOT EXISTS idx_promo_redemptions_tg_id ON promo_code_redemptions(tg_id)",
            "CREATE INDEX IF NOT EXISTS idx_happ_devices_tg_seen ON happ_devices(tg_id, last_seen DESC)",
            "CREATE INDEX IF NOT EXISTS idx_marketing_assets_campaign ON marketing_assets(campaign_id, id)",
            "CREATE INDEX IF NOT EXISTS idx_marketing_clicks_campaign_time ON marketing_clicks(campaign_id, clicked_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_client_traffic_updated ON client_traffic_counters(updated_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_client_ip_history_last_seen ON client_ip_history(client_id, last_seen_at DESC)",
        ):
            await conn.execute(statement)
