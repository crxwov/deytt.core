"""AmneziaWG: месячные квоты пользователей."""


async def apply(conn) -> None:
        # ── AmneziaWG: месячная квота на пользователя ────────────────
        # used_bytes копит ТОЛЬКО положительный прирост суммарного
        # трафика клиента (last_sum — watermark), поэтому перевыпуск
        # ключа (счётчик-на-нуль) не обнуляет израсходованное.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS awg_plans (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                quota_bytes BIGINT NOT NULL CHECK (quota_bytes >= 0),
                used_bytes BIGINT NOT NULL DEFAULT 0 CHECK (used_bytes >= 0),
                last_sum BIGINT NOT NULL DEFAULT 0,
                status VARCHAR(16) NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'revoked')),
                note VARCHAR(255) DEFAULT '',
                expires_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        quota_check = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid='awg_plans'::regclass "
            "AND conname='awg_plans_quota_bytes_check'"
        )
        if isinstance(quota_check, str) and "quota_bytes > 0" in quota_check:
            await conn.execute(
                "ALTER TABLE awg_plans DROP CONSTRAINT awg_plans_quota_bytes_check"
            )
            quota_check = None
        if not quota_check:
            await conn.execute(
                "ALTER TABLE awg_plans ADD CONSTRAINT awg_plans_quota_bytes_check "
                "CHECK (quota_bytes >= 0)"
            )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_awg_plans_tg_active "
            "ON awg_plans(tg_id) WHERE status = 'active'"
        )


