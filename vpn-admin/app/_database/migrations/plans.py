"""Proxy-планы: общая квота пользователя по узлам."""


async def apply(conn) -> None:
        # ── планы прокси: общая квота на пользователя по всем узлам ──
        # Транспорт узла: 'ssh' (ребро через edge-реестр) или 'local'
        # (control plane — та же машина, root-SSH запрещён sshd).
        await conn.execute(
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS "
            "mtproxy_transport VARCHAR(8) NOT NULL DEFAULT 'ssh' "
            "CHECK (mtproxy_transport IN ('ssh', 'local'))"
        )
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS proxy_plans (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                quota_bytes BIGINT NOT NULL CHECK (quota_bytes >= 0),
                per_key_conns INTEGER NOT NULL DEFAULT 32
                    CHECK (per_key_conns BETWEEN 1 AND 512),
                used_bytes BIGINT NOT NULL DEFAULT 0 CHECK (used_bytes >= 0),
                expires_at TIMESTAMP,
                status VARCHAR(16) NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'revoked')),
                note VARCHAR(255) DEFAULT '',
                trial_unlimited_until TIMESTAMP,
                trial_base_quota_bytes BIGINT,
                trial_base_used_bytes BIGINT,
                quota_exempt_bytes BIGINT NOT NULL DEFAULT 0 CHECK (quota_exempt_bytes >= 0),
                self_grant_claimed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await conn.execute(
            "ALTER TABLE proxy_plans DROP CONSTRAINT IF EXISTS proxy_plans_quota_bytes_check"
        )
        await conn.execute(
            "ALTER TABLE proxy_plans ADD CONSTRAINT proxy_plans_quota_bytes_check CHECK (quota_bytes >= 0)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_proxy_plans_tg_active "
            "ON proxy_plans(tg_id) WHERE status = 'active'"
        )
        # Ключи плана живут в tg_proxies и связаны через plan_id; удаление
        # плана не затирает ключи (ON DELETE SET NULL) — их судьба отдельна.
        await conn.execute(
            "ALTER TABLE tg_proxies ADD COLUMN IF NOT EXISTS "
            "plan_id INTEGER REFERENCES proxy_plans(id) ON DELETE SET NULL"
        )
        # Схлопнуть исторические дубли до включения инварианта. Оставляем
        # самый новый активный план пользователя, старые ключи отзываем.
        await conn.execute("""
            UPDATE tg_proxies p
            SET status='revoked', revoked_at=COALESCE(revoked_at, CURRENT_TIMESTAMP),
                updated_at=CURRENT_TIMESTAMP
            WHERE p.status='active' AND p.plan_id IN (
                SELECT old.id FROM proxy_plans old
                JOIN proxy_plans newer ON newer.tg_id=old.tg_id
                    AND newer.status='active' AND newer.id > old.id
                WHERE old.status='active'
            )
        """)
        await conn.execute("""
            UPDATE proxy_plans old
            SET status='revoked', revoked_at=COALESCE(revoked_at, CURRENT_TIMESTAMP),
                updated_at=CURRENT_TIMESTAMP
            WHERE old.status='active' AND EXISTS (
                SELECT 1 FROM proxy_plans newer
                WHERE newer.tg_id=old.tg_id AND newer.status='active' AND newer.id > old.id
            )
        """)
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_proxy_plans_one_active_tg "
            "ON proxy_plans(tg_id) WHERE status='active'"
        )
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_tg_proxies_one_active_plan_server "
            "ON tg_proxies(plan_id, server_id) WHERE status='active' AND plan_id IS NOT NULL"
        )
        await conn.execute(
            "ALTER TABLE proxy_plans ADD COLUMN IF NOT EXISTS self_grant_claimed_at TIMESTAMP"
        )
        await conn.execute("ALTER TABLE proxy_plans ADD COLUMN IF NOT EXISTS trial_unlimited_until TIMESTAMP")
        await conn.execute("ALTER TABLE proxy_plans ADD COLUMN IF NOT EXISTS trial_base_quota_bytes BIGINT")
        await conn.execute("ALTER TABLE proxy_plans ADD COLUMN IF NOT EXISTS trial_base_used_bytes BIGINT")
        await conn.execute("ALTER TABLE proxy_plans ADD COLUMN IF NOT EXISTS quota_exempt_bytes BIGINT NOT NULL DEFAULT 0")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS proxy_issue_requests (
                request_key VARCHAR(255) PRIMARY KEY,
                state VARCHAR(16) NOT NULL DEFAULT 'pending',
                response JSONB,
                error VARCHAR(255),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS awg_issue_requests (
                request_key VARCHAR(255) PRIMARY KEY,
                state VARCHAR(16) NOT NULL DEFAULT 'pending',
                response JSONB,
                error VARCHAR(255),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
