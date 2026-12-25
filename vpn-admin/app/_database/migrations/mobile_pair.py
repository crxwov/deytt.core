"""Shared one-time challenge storage for native Telegram account pairing."""


async def apply(conn) -> None:
    await conn.execute(
        """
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
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tg_mobile_pair_username_created "
        "ON tg_mobile_pair_challenges(username_hint, created_at DESC)"
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tg_mobile_pair_expiry "
        "ON tg_mobile_pair_challenges(expires_at)"
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tg_mobile_pair_cabinet "
        "ON tg_mobile_pair_challenges(tg_id, created_at DESC) WHERE code_hash LIKE 'v2%'"
    )
