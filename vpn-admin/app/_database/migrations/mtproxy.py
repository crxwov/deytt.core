"""MTProxy: таблицы tg_proxies и счётчиков трафика."""


async def apply(conn) -> None:
        # ── MTProxy: Telegram-прокси (персональные ключи) ────────────
        for statement in (
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS mtproxy_enabled BOOLEAN DEFAULT FALSE",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS mtproxy_endpoint VARCHAR(255) DEFAULT ''",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS mtproxy_port INTEGER DEFAULT 443",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS mtproxy_tls_domain VARCHAR(255) DEFAULT ''",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS mtproxy_installed_at TIMESTAMP",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS mtproxy_config_hash VARCHAR(64) DEFAULT ''",
        ):
            await conn.execute(statement)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tg_proxies (
                id SERIAL PRIMARY KEY,
                tg_id BIGINT NOT NULL,
                name VARCHAR(64) NOT NULL UNIQUE,
                server_id INTEGER REFERENCES servers(id) ON DELETE SET NULL,
                endpoint VARCHAR(255) NOT NULL,
                port INTEGER NOT NULL,
                secret_hex VARCHAR(32) NOT NULL UNIQUE,
                tls_domain VARCHAR(255) NOT NULL DEFAULT '',
                mode VARCHAR(10) NOT NULL DEFAULT 'tls'
                    CHECK (mode IN ('tls', 'secure', 'classic')),
                max_conns INTEGER NOT NULL DEFAULT 32 CHECK (max_conns BETWEEN 1 AND 512),
                quota_bytes BIGINT NOT NULL DEFAULT 0 CHECK (quota_bytes >= 0),
                expires_at TIMESTAMP,
                status VARCHAR(16) NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'revoked')),
                note VARCHAR(255) DEFAULT '',
                curr_connects INTEGER NOT NULL DEFAULT 0,
                last_seen_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_proxies_tg_id ON tg_proxies(tg_id)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tg_proxies_server_active "
            "ON tg_proxies(server_id) WHERE status = 'active'"
        )

        # Кумулятивный трафик: checkpoint-схема как в client_traffic_counters.
        # Счётчики mtprotoproxy живут в памяти процесса и обнуляются при
        # рестарте; смена epoch (uptime-метка процесса) начинает новый отсчёт,
        # поэтому байты, наработанные между последним снятием и рестартом,
        # теряются, но не задваиваются.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tg_proxy_counters (
                proxy_id INTEGER NOT NULL REFERENCES tg_proxies(id) ON DELETE CASCADE,
                counter_epoch VARCHAR(100) NOT NULL,
                checkpoint_octets BIGINT NOT NULL DEFAULT 0 CHECK (checkpoint_octets >= 0),
                total_octets BIGINT NOT NULL DEFAULT 0 CHECK (total_octets >= 0),
                checkpoint_connects BIGINT NOT NULL DEFAULT 0 CHECK (checkpoint_connects >= 0),
                total_connects BIGINT NOT NULL DEFAULT 0 CHECK (total_connects >= 0),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                PRIMARY KEY (proxy_id)
            )
        """)


