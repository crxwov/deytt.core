"""Таблица servers и seed control-plane."""

import json
from urllib.parse import urlparse

from app._database.shared import logger, settings


async def apply(conn) -> None:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS servers (
                id SERIAL PRIMARY KEY,
                host VARCHAR(255) NOT NULL,
                region VARCHAR(50) DEFAULT 'unknown',
                protocol_ports JSONB DEFAULT '{}',
                is_active BOOLEAN DEFAULT TRUE,
                role VARCHAR(20) DEFAULT 'data-plane' CHECK (role IN ('control-plane', 'data-plane')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_servers_active ON servers(is_active)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_servers_role ON servers(role)")
        for statement in (
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS name VARCHAR(100)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS domain VARCHAR(255)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS ssh_host VARCHAR(255)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS ssh_user VARCHAR(32) DEFAULT 'root'",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS ssh_port INTEGER DEFAULT 22",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS ssh_fingerprint VARCHAR(160)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS provisioning_status VARCHAR(24) DEFAULT 'ready'",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS provisioning_step VARCHAR(120)",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS last_error TEXT",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS provisioned_at TIMESTAMP",
            "ALTER TABLE servers ADD COLUMN IF NOT EXISTS last_checked_at TIMESTAMP",
        ):
            await conn.execute(statement)
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_servers_domain_unique "
            "ON servers(domain) WHERE domain IS NOT NULL"
        )

        server_count = await conn.fetchval("SELECT COUNT(*) FROM servers")
        if server_count == 0:
            server_host = urlparse(settings.server_url).hostname or settings.server_url
            await conn.execute("""
                INSERT INTO servers (host, region, protocol_ports, is_active, role)
                VALUES ($1, $2, $3, $4, $5)
            """, server_host, 'unknown',
            json.dumps({
                "hysteria": [8443, 8444, 8445, 8446],
                "amnezia": [51820, 51823],
                "xray": [settings.vless_internal_port],
            }),
            True, 'control-plane')
            logger.info("[DB] Default server seeded")
        else:
            logger.info("[DB] Servers table ready (%d servers)", server_count)

