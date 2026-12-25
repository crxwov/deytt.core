"""Core database operations."""

import json

from database_shared import *  # noqa: F401,F403
from _database.users import hash_auth_token


class CoreMixin:
    @classmethod
    async def connect(cls):
        """Создаёт пул соединений с БД"""
        if cls._pool is None:
            cls._pool = await asyncpg.create_pool(
                DATABASE_DSN,
                min_size=DB_POOL_MIN_SIZE,
                max_size=DB_POOL_MAX_SIZE,
                command_timeout=30,
            )
            logger.info("[DB] Подключение установлено")

    @classmethod
    async def close(cls):
        """Закрывает пул соединений"""
        if cls._pool:
            await cls._pool.close()
            cls._pool = None
            logger.info("[DB] Подключение закрыто")

    @classmethod
    async def execute(cls, query: str, *args) -> Any:
        """Выполняет SQL запрос"""
        async with cls._pool.acquire() as conn:
            return await conn.execute(query, *args)

    @classmethod
    async def fetchrow(cls, query: str, *args) -> Optional[asyncpg.Record]:
        """Возвращает одну строку"""
        async with cls._pool.acquire() as conn:
            return await conn.fetchrow(query, *args)

    @classmethod
    async def fetch(cls, query: str, *args) -> List[asyncpg.Record]:
        """Возвращает все строки"""
        async with cls._pool.acquire() as conn:
            return await conn.fetch(query, *args)

    @classmethod
    async def ensure_migrated(cls):
        """Создаёт недостающие таблицы и колонки"""
        # Базовые таблицы создаются и ботом, чтобы порядок первого запуска
        # компонентов не имел значения.
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS tg_users (
                tg_id BIGINT PRIMARY KEY,
                username VARCHAR(255) DEFAULT '',
                first_name VARCHAR(255) DEFAULT '',
                invite_code VARCHAR(255),
                registered_at TIMESTAMP DEFAULT NOW(),
                access_type VARCHAR(20) DEFAULT 'none',
                lang VARCHAR(5) DEFAULT 'ru',
                ui_theme VARCHAR(10) NOT NULL DEFAULT 'theme3',
                role VARCHAR(20) DEFAULT 'user',
                auth_hash VARCHAR(80),
                sub_token VARCHAR(64),
                blocked_at TIMESTAMP,
                failed_attempts INTEGER DEFAULT 0,
                trial_awg_started_at TIMESTAMP,
                last_activity TIMESTAMP,
                last_bot_message_id BIGINT,
                anchor_message_id BIGINT,
                subscription_expires_at TIMESTAMP,
                trial_used_at TIMESTAMP,
                promo_discount_percent SMALLINT NOT NULL DEFAULT 0,
                promo_discount_expires_at TIMESTAMP,
                onboarding_completed_at TIMESTAMP
            )
        """)

        await cls.execute("""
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
            )
        """)

        # Создаём таблицу user_actions если нет
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS user_actions (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                action_type VARCHAR(100) NOT NULL,
                payload TEXT,
                timestamp TIMESTAMP DEFAULT NOW()
            )
        """)

        # Создаём таблицу translations если нет
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS translations (
                id SERIAL PRIMARY KEY,
                lang VARCHAR(5) NOT NULL,
                key VARCHAR(200) NOT NULL,
                value TEXT NOT NULL,
                UNIQUE(lang, key)
            )
        """)

        # Создаём таблицу tickets если нет
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                status VARCHAR(20) DEFAULT 'open',
                message_text TEXT,
                survey_data JSONB,
                created_at TIMESTAMP DEFAULT NOW(),
                closed_at TIMESTAMP,
                admin_reply_message_id BIGINT
            )
        """)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS checkout_quotes (
                quote_id VARCHAR(32) PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                provider VARCHAR(16) NOT NULL CHECK (provider IN ('stars', 'platega')),
                purchase_code VARCHAR(160) NOT NULL,
                purchase_snapshot JSONB NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await cls.execute(
            "CREATE TABLE IF NOT EXISTS tariff_price_catalog ("
            "singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton), "
            "prices JSONB NOT NULL, revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0), "
            "schema_version SMALLINT NOT NULL DEFAULT 2, previous_prices JSONB, "
            "previous_revision INTEGER, "
            "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
        )
        from config import CUSTOM_TARIFFS_BY_DEVICES, TARIFFS

        price_catalog = {
            "presets": {
                code: {"rubles": tariff["rubles"], "stars": tariff["stars"]}
                for code, tariff in TARIFFS.items()
            },
            "custom": {
                str(devices): {"rubles": tariff["rubles"], "stars": tariff["stars"]}
                for devices, tariff in CUSTOM_TARIFFS_BY_DEVICES.items()
            },
        }
        await cls.execute(
            "INSERT INTO tariff_price_catalog (singleton, prices) VALUES (TRUE, $1::jsonb) "
            "ON CONFLICT (singleton) DO NOTHING",
            json.dumps(price_catalog, separators=(",", ":")),
        )
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                telegram_charge_id VARCHAR(255) NOT NULL UNIQUE,
                tariff_code VARCHAR(20) NOT NULL,
                stars_amount INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS promo_codes (
                id SERIAL PRIMARY KEY,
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
            )
        """)
        await cls.execute(
            "ALTER TABLE promo_codes ADD COLUMN IF NOT EXISTS reward_tariff_code VARCHAR(20)"
        )
        await cls.execute("ALTER TABLE promo_codes ADD COLUMN IF NOT EXISTS discount_percent SMALLINT NOT NULL DEFAULT 0")
        await cls.execute("ALTER TABLE promo_codes ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP")
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS promo_campaign_migrations (
                campaign_key VARCHAR(80) PRIMARY KEY,
                applied_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await cls.execute("""
            INSERT INTO promo_codes
                (code, reward_type, reward_value, reward_tariff_code, max_uses,
                 discount_percent, expires_at, is_active)
            SELECT 'EXAMPLE_TRIAL_PROMO', 'trial_discount', 14, 'family', NULL,
                   20, TIMESTAMP '2026-12-01 00:00:00', TRUE
            WHERE NOT EXISTS (
                SELECT 1 FROM promo_campaign_migrations
                WHERE campaign_key='example-trial-discount-v1'
            )
            ON CONFLICT (code) DO UPDATE SET
                reward_type=EXCLUDED.reward_type,
                reward_value=EXCLUDED.reward_value,
                reward_tariff_code=EXCLUDED.reward_tariff_code,
                max_uses=EXCLUDED.max_uses,
                discount_percent=EXCLUDED.discount_percent,
                expires_at=EXCLUDED.expires_at,
                is_active=TRUE
        """)
        await cls.execute("""
            INSERT INTO promo_campaign_migrations (campaign_key)
            VALUES ('example-trial-discount-v1') ON CONFLICT DO NOTHING
        """)
        await cls.execute("""
            INSERT INTO promo_codes
                (code, reward_type, max_uses, discount_percent, expires_at, is_active)
            SELECT 'EXAMPLE_DISCOUNT_PROMO', 'discount', 1, 35, TIMESTAMP '2026-12-10 00:00:00', TRUE
            WHERE NOT EXISTS (
                SELECT 1 FROM promo_campaign_migrations
                WHERE campaign_key='example-discount-v1'
            )
            ON CONFLICT (code) DO UPDATE SET
                reward_type=EXCLUDED.reward_type,
                max_uses=EXCLUDED.max_uses,
                discount_percent=EXCLUDED.discount_percent,
                expires_at=EXCLUDED.expires_at,
                is_active=TRUE
        """)
        await cls.execute("""
            INSERT INTO promo_campaign_migrations (campaign_key)
            VALUES ('example-discount-v1') ON CONFLICT DO NOTHING
        """)
        await cls.execute(
            "ALTER TABLE payments ADD COLUMN IF NOT EXISTS reversed_at TIMESTAMP"
        )
        await cls.execute(
            "ALTER TABLE payments ADD COLUMN IF NOT EXISTS reversal_cleanup_pending BOOLEAN NOT NULL DEFAULT FALSE"
        )
        await cls.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS paid_amount NUMERIC(18,2)")
        await cls.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS currency VARCHAR(3)")
        await cls.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS checkout_quote_id VARCHAR(32)")
        await cls.execute(
            "ALTER TABLE payments ADD COLUMN IF NOT EXISTS entitlement_status "
            "VARCHAR(24) NOT NULL DEFAULT 'unknown'"
        )
        await cls.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS entitlement_issue VARCHAR(48)")
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS promo_code_redemptions (
                id SERIAL PRIMARY KEY,
                promo_code_id INTEGER NOT NULL REFERENCES promo_codes(id) ON DELETE CASCADE,
                tg_id BIGINT NOT NULL,
                redeemed_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(promo_code_id, tg_id)
            )
        """)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS promo_code_attempts (
                tg_id BIGINT PRIMARY KEY REFERENCES tg_users(tg_id) ON DELETE CASCADE,
                failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
                window_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                blocked_until TIMESTAMPTZ
            )
        """)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS proxy_grant_outbox (
                operation_id VARCHAR(255) PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                months INTEGER NOT NULL,
                quota_gb INTEGER NOT NULL,
                state VARCHAR(16) NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error VARCHAR(255),
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS awg_grant_outbox (
                operation_id VARCHAR(255) PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                months INTEGER NOT NULL,
                quota_gb INTEGER NOT NULL DEFAULT 30,
                state VARCHAR(16) NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error VARCHAR(255),
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        await cls.execute(
            "ALTER TABLE awg_grant_outbox ADD COLUMN IF NOT EXISTS "
            "quota_gb INTEGER NOT NULL DEFAULT 30"
        )
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS referrals (
                invitee_tg_id BIGINT PRIMARY KEY REFERENCES tg_users(tg_id) ON DELETE CASCADE,
                inviter_tg_id BIGINT NOT NULL REFERENCES tg_users(tg_id) ON DELETE CASCADE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), rewarded_at TIMESTAMPTZ,
                reward_days INTEGER, CHECK (invitee_tg_id <> inviter_tg_id),
                CHECK (reward_days IS NULL OR reward_days > 0)
            )
        """)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS user_claim_history (
                tg_id BIGINT PRIMARY KEY,
                trial_claimed_at TIMESTAMPTZ,
                referral_rewarded_at TIMESTAMPTZ
            )
        """)
        await cls.execute("""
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
            )
        """)
        await cls.execute(
            "ALTER TABLE happ_devices ADD COLUMN IF NOT EXISTS blocked_at TIMESTAMPTZ"
        )
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS channel_membership_checks (
                tg_id BIGINT PRIMARY KEY,
                is_member BOOLEAN NOT NULL,
                checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)

        # Добавляем колонку failed_attempts в tg_users если нет
        try:
            await cls.execute("""
                ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS failed_attempts INTEGER DEFAULT 0
            """)
        except Exception:
            pass

        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS last_bot_message_id BIGINT"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS anchor_message_id BIGINT"
        )
        await cls.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_expires_at TIMESTAMP")
        await cls.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS trial_used_at TIMESTAMP")
        await cls.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS promo_discount_percent SMALLINT NOT NULL DEFAULT 0")
        await cls.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS promo_discount_expires_at TIMESTAMP")
        await cls.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS onboarding_completed_at TIMESTAMP")
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS ui_theme VARCHAR(10) NOT NULL DEFAULT 'theme3'"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_tariff_code VARCHAR(20)"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_device_limit INTEGER"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS "
            "subscription_bonus_devices SMALLINT NOT NULL DEFAULT 0 CHECK (subscription_bonus_devices >= 0)"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS "
            "subscription_unlimited_devices BOOLEAN NOT NULL DEFAULT FALSE"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_traffic_limit_bytes BIGINT"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_traffic_used_bytes BIGINT NOT NULL DEFAULT 0"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_traffic_used_rx_bytes BIGINT"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_traffic_used_tx_bytes BIGINT"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_traffic_period_started_at TIMESTAMP"
        )
        await cls.execute(
            "ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS subscription_started_at TIMESTAMP"
        )
        await cls.execute("ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS email VARCHAR(255)")
        await cls.execute("CREATE INDEX IF NOT EXISTS idx_tg_users_email ON tg_users (LOWER(email))")
        await cls.execute("""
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
        await cls.execute("CREATE INDEX IF NOT EXISTS idx_email_codes_lookup ON email_verification_codes(LOWER(email), code)")

        # Добавляем колонку auth_hash если нет
        try:
            await cls.execute("""
                ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS auth_hash VARCHAR(80)
            """)
        except Exception:
            pass

        # Добавляем колонку blocked_at если нет
        try:
            await cls.execute("""
                ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS blocked_at TIMESTAMP
            """)
        except Exception:
            pass

        # Добавляем колонку sub_token если нет
        try:
            await cls.execute("""
                ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS sub_token VARCHAR(64)
            """)
        except Exception:
            pass

        # Добавляем колонку trial_awg_started_at если нет
        try:
            await cls.execute("""
                ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS trial_awg_started_at TIMESTAMP
            """)
        except Exception:
            pass

        # Добавляем колонку last_activity если нет
        try:
            await cls.execute("""
                ALTER TABLE tg_users ADD COLUMN IF NOT EXISTS last_activity TIMESTAMP
            """)
        except Exception:
            pass

        # Existing raw bearer tokens remain valid after hashing because the
        # user-facing token itself is unchanged. Only the database value changes.
        try:
            await cls.execute(
                "ALTER TABLE tg_users ALTER COLUMN auth_hash TYPE VARCHAR(80)"
            )
            legacy_rows = await cls.fetch(
                "SELECT tg_id, auth_hash FROM tg_users "
                "WHERE auth_hash IS NOT NULL AND auth_hash NOT LIKE 'sha256$%'"
            )
            for row in legacy_rows:
                await cls.execute(
                    "UPDATE tg_users SET auth_hash=$1 WHERE tg_id=$2 AND auth_hash=$3",
                    hash_auth_token(row["auth_hash"]), row["tg_id"], row["auth_hash"],
                )
        except (AttributeError, KeyError, TypeError):
            # Minimal migration fakes used by unit tests may not implement fetch.
            pass

        # Индексы общих горячих запросов бота и админки. Все они безопасны
        # для повторного запуска и не меняют существующие данные.
        for statement in (
            "CREATE INDEX IF NOT EXISTS idx_clients_tg_id_active ON clients(tg_id, is_active)",
            "CREATE INDEX IF NOT EXISTS idx_clients_type_active ON clients(type, is_active)",
            "CREATE INDEX IF NOT EXISTS idx_tg_users_auth_hash ON tg_users(auth_hash) WHERE auth_hash IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS idx_tg_users_sub_token ON tg_users(sub_token) WHERE sub_token IS NOT NULL",
            "CREATE INDEX IF NOT EXISTS idx_user_actions_tg_time ON user_actions(tg_id, timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_tickets_tg_status ON tickets(tg_id, status)",
            "CREATE INDEX IF NOT EXISTS idx_promo_codes_active ON promo_codes(is_active)",
            "CREATE INDEX IF NOT EXISTS idx_promo_redemptions_tg_id ON promo_code_redemptions(tg_id)",
            "CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_tg_id)",
            "CREATE INDEX IF NOT EXISTS idx_happ_devices_tg_seen ON happ_devices(tg_id, last_seen DESC)",
            "CREATE INDEX IF NOT EXISTS idx_channel_membership_checks_status ON channel_membership_checks(is_member)",
        ):
            await cls.execute(statement)

        try:
            await cls.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_active_awg_ip "
                "ON clients(ip_address) "
                "WHERE is_active=1 AND type IN ('wireguard', 'wireguard31', 'amnezia_isolated') "
                "AND ip_address IS NOT NULL AND ip_address <> ''"
            )
        except Exception as exc:
            logger.warning("[DB] Не удалось создать уникальный индекс idx_clients_active_awg_ip: %s", exc)

        # One-time mobile pairing is shared with vpn-admin. Only challenge
        # digests and an HMAC of the short code are persisted.
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS tg_mobile_pair_challenges (
                challenge_hash CHAR(64) PRIMARY KEY,
                username_hint VARCHAR(32) NOT NULL,
                tg_id BIGINT,
                tg_username VARCHAR(32),
                code_hash CHAR(64),
                created_at TIMESTAMP NOT NULL,
                expires_at TIMESTAMP NOT NULL,
                sent_at TIMESTAMP,
                consumed_at TIMESTAMP,
                failed_attempts SMALLINT NOT NULL DEFAULT 0
            )
        """)
        await cls.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_mobile_pair_username_created "
            "ON tg_mobile_pair_challenges(username_hint, created_at DESC)"
        )
        await cls.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_mobile_pair_expiry "
            "ON tg_mobile_pair_challenges(expires_at)"
        )

        # The legacy unlimited code was public and must never be restored or usable.
        await cls.execute(
            "UPDATE promo_codes SET is_active=FALSE "
            "WHERE code='2w2pw' AND reward_type='unlimited' AND is_active=TRUE"
        )

        # Таблица истории отправленных уведомлений (защита от дублирования)
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS sent_notifications (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                notification_type VARCHAR(64) NOT NULL,
                entity_key VARCHAR(128) NOT NULL,
                sent_at TIMESTAMP DEFAULT NOW(),
                CONSTRAINT uq_sent_notifications UNIQUE (tg_id, notification_type, entity_key)
            )
        """)
        await cls.execute("""
            CREATE INDEX IF NOT EXISTS idx_sent_notifications_lookup
            ON sent_notifications (tg_id, notification_type, entity_key)
        """)

        # Таблица отзывов еженедельного опроса качества сети
        await cls.execute("""
            CREATE TABLE IF NOT EXISTS network_quality_feedback (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                rating INTEGER NOT NULL,
                country VARCHAR(32),
                protocol VARCHAR(32),
                comment TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        await cls.execute("""
            CREATE INDEX IF NOT EXISTS idx_network_quality_feedback_tg
            ON network_quality_feedback (tg_id, created_at DESC)
        """)

        logger.info("[DB] Миграции завершены")
