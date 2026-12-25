"""Track delivery state and safe retries for admin support replies."""


async def apply(conn) -> None:
    await conn.execute(
        """
        ALTER TABLE support_ticket_messages
            ADD COLUMN IF NOT EXISTS delivery_status VARCHAR(24) NOT NULL DEFAULT 'delivered',
            ADD COLUMN IF NOT EXISTS idempotency_key UUID,
            ADD COLUMN IF NOT EXISTS admin_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL;

        CREATE UNIQUE INDEX IF NOT EXISTS idx_support_ticket_messages_idempotency
        ON support_ticket_messages(idempotency_key)
        """
    )
