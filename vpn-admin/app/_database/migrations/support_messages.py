"""Persist messages shared by the mobile support thread and Telegram bot."""


async def apply(conn) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS support_ticket_messages (
            id BIGSERIAL PRIMARY KEY,
            ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            tg_id BIGINT NOT NULL,
            sender VARCHAR(12) NOT NULL CHECK (sender IN ('user', 'support')),
            message_text TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_support_ticket_messages_thread
        ON support_ticket_messages(ticket_id, id)
        """
    )
