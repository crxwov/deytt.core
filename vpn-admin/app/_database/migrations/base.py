"""Базовая схема: пользователи, клиенты, тикеты, промокоды, маркетинг."""


async def apply(conn) -> None:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(100) NOT NULL UNIQUE,
                password TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS login_rate_limits (
                ip_address VARCHAR(64) PRIMARY KEY,
                failed_count INTEGER NOT NULL DEFAULT 0,
                window_started_at TIMESTAMP NOT NULL DEFAULT NOW(),
                blocked_until TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS tg_users (
                tg_id BIGINT PRIMARY KEY,
                username VARCHAR(255) DEFAULT '',
                first_name VARCHAR(255) DEFAULT '',
                invite_code VARCHAR(255),
                registered_at TIMESTAMP DEFAULT NOW(),
                access_type VARCHAR(20) DEFAULT 'premium',
                lang VARCHAR(5) DEFAULT 'ru',
                role VARCHAR(20) DEFAULT 'user',
                auth_hash VARCHAR(80),
                sub_token VARCHAR(64),
                blocked_at TIMESTAMP,
                failed_attempts INTEGER DEFAULT 0,
                trial_awg_started_at TIMESTAMP,
                last_activity TIMESTAMP,
                last_bot_message_id BIGINT,
                subscription_expires_at TIMESTAMP,
                trial_used_at TIMESTAMP,
                promo_discount_percent SMALLINT NOT NULL DEFAULT 0,
                promo_discount_expires_at TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS clients (
                id SERIAL PRIMARY KEY,
                name VARCHAR(255) NOT NULL UNIQUE,
                type VARCHAR(20) NOT NULL,
                config TEXT,
                client_pubkey VARCHAR(255),
                ip_address VARCHAR(64),
                created_at TIMESTAMP DEFAULT NOW(),
                first_seen VARCHAR(64) DEFAULT 'never',
                is_active INTEGER NOT NULL DEFAULT 1,
                tg_id BIGINT
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token VARCHAR(255) PRIMARY KEY,
                data TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_actions (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                action_type VARCHAR(100) NOT NULL,
                payload TEXT,
                timestamp TIMESTAMP DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS translations (
                id SERIAL PRIMARY KEY,
                lang VARCHAR(5) NOT NULL,
                key VARCHAR(200) NOT NULL,
                value TEXT NOT NULL,
                UNIQUE(lang, key)
            );

            CREATE TABLE IF NOT EXISTS tickets (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                status VARCHAR(20) DEFAULT 'open',
                message_text TEXT,
                survey_data JSONB,
                created_at TIMESTAMP DEFAULT NOW(),
                closed_at TIMESTAMP,
                admin_reply_message_id BIGINT
            );

            CREATE TABLE IF NOT EXISTS promo_codes (
                id BIGSERIAL PRIMARY KEY,
                code VARCHAR(64) NOT NULL UNIQUE,
                reward_type VARCHAR(20) NOT NULL DEFAULT 'months',
                reward_value INTEGER,
                reward_tariff_code VARCHAR(20),
                max_uses INTEGER,
                used_count INTEGER NOT NULL DEFAULT 0,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                discount_percent SMALLINT NOT NULL DEFAULT 0,
                expires_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS promo_code_redemptions (
                id SERIAL PRIMARY KEY,
                promo_code_id INTEGER NOT NULL REFERENCES promo_codes(id) ON DELETE CASCADE,
                tg_id BIGINT NOT NULL,
                redeemed_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(promo_code_id, tg_id)
            );

            CREATE TABLE IF NOT EXISTS happ_devices (
                id BIGSERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL REFERENCES tg_users(tg_id) ON DELETE CASCADE,
                hwid VARCHAR(64) NOT NULL,
                device_os VARCHAR(64) DEFAULT '',
                os_version VARCHAR(64) DEFAULT '',
                device_model VARCHAR(160) DEFAULT '',
                user_agent VARCHAR(255) DEFAULT '',
                first_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE(tg_id, hwid)
            );

            CREATE TABLE IF NOT EXISTS referrals (
                invitee_tg_id BIGINT PRIMARY KEY REFERENCES tg_users(tg_id) ON DELETE CASCADE,
                inviter_tg_id BIGINT NOT NULL REFERENCES tg_users(tg_id) ON DELETE CASCADE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), rewarded_at TIMESTAMPTZ,
                reward_days INTEGER, CHECK (invitee_tg_id <> inviter_tg_id),
                CHECK (reward_days IS NULL OR reward_days > 0)
            );

            CREATE TABLE IF NOT EXISTS user_claim_history (
                tg_id BIGINT PRIMARY KEY,
                trial_claimed_at TIMESTAMPTZ,
                referral_rewarded_at TIMESTAMPTZ
            );

            CREATE TABLE IF NOT EXISTS marketing_campaigns (
                id SERIAL PRIMARY KEY,
                slug VARCHAR(80) NOT NULL UNIQUE,
                name VARCHAR(160) NOT NULL,
                board VARCHAR(160) NOT NULL,
                destination_url TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS marketing_assets (
                id SERIAL PRIMARY KEY,
                campaign_id INTEGER NOT NULL REFERENCES marketing_campaigns(id) ON DELETE CASCADE,
                slug VARCHAR(100) NOT NULL,
                original_name VARCHAR(255) NOT NULL,
                stored_name VARCHAR(255) NOT NULL,
                media_type VARCHAR(80) NOT NULL,
                created_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(campaign_id, slug)
            );

            CREATE TABLE IF NOT EXISTS marketing_clicks (
                id BIGSERIAL PRIMARY KEY,
                campaign_id INTEGER NOT NULL REFERENCES marketing_campaigns(id) ON DELETE CASCADE,
                asset_id INTEGER REFERENCES marketing_assets(id) ON DELETE SET NULL,
                event_type VARCHAR(24) NOT NULL DEFAULT 'telegram_click',
                clicked_at TIMESTAMP DEFAULT NOW(),
                referrer TEXT,
                user_agent TEXT
            )
        """)
        await conn.execute(
            "ALTER TABLE promo_codes "
            "ADD COLUMN IF NOT EXISTS reward_tariff_code VARCHAR(20)"
        )
        await conn.execute("ALTER TABLE promo_codes ADD COLUMN IF NOT EXISTS discount_percent SMALLINT NOT NULL DEFAULT 0")
        await conn.execute("ALTER TABLE promo_codes ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP")
        await conn.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS promo_discount_percent SMALLINT NOT NULL DEFAULT 0")
        await conn.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS promo_discount_expires_at TIMESTAMP")
        await conn.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS email VARCHAR(255)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_tg_users_email ON tg_users (LOWER(email))")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS email_verification_codes (
                id SERIAL PRIMARY KEY,
                email VARCHAR(255) NOT NULL,
                code VARCHAR(16) NOT NULL,
                tg_id BIGINT,
                purpose VARCHAR(32) NOT NULL DEFAULT 'login',
                created_at TIMESTAMP DEFAULT NOW(),
                expires_at TIMESTAMP NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                used_at TIMESTAMP
            )
        """)
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_email_codes_lookup ON email_verification_codes(LOWER(email), code)")
        try:
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_active_awg_ip "
                "ON clients(ip_address) "
                "WHERE is_active=1 AND type IN ('wireguard', 'wireguard31', 'amnezia_isolated') "
                "AND ip_address IS NOT NULL AND ip_address <> ''"
            )
        except Exception:
            pass
