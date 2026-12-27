"""Support database operations."""

from database_shared import (
    Dict,
    List,
    Optional,
    logger,
)


class SupportMixin:
    @classmethod
    async def create_ticket(cls, tg_id: int, message_text: str,
                           survey_data: Dict = None) -> Optional[int]:
        """Создаёт новый тикет"""
        import json
        try:
            row = await cls.fetchrow(
                "INSERT INTO tickets (tg_id, message_text, survey_data, status, created_at) "
                "VALUES ($1, $2, $3, 'open', NOW()) RETURNING id",
                tg_id, message_text, json.dumps(survey_data) if survey_data else None
            )
            return row["id"] if row else None
        except Exception as e:
            logger.error(f"[DB] Ошибка создания тикета: {e}")
            return None

    @classmethod
    async def get_open_ticket(cls, tg_id: int) -> Optional[Dict]:
        """Получает последний открытый тикет пользователя"""
        row = await cls.fetchrow(
            "SELECT id, status, message_text, survey_data, created_at, admin_reply_message_id "
            "FROM tickets WHERE tg_id = $1 AND status = 'open' ORDER BY created_at DESC LIMIT 1",
            tg_id
        )
        if row:
            return dict(row)
        return None

    @classmethod
    async def count_open_tickets(cls, tg_id: int) -> int:
        """Считает количество открытых тикетов пользователя"""
        row = await cls.fetchrow(
            "SELECT COUNT(*) as cnt FROM tickets WHERE tg_id = $1 AND status = 'open'",
            tg_id
        )
        return row["cnt"] if row else 0

    @classmethod
    async def get_open_tickets(cls, tg_id: int) -> List[Dict]:
        """Получает все открытые тикеты пользователя"""
        rows = await cls.fetch(
            "SELECT id, status, message_text, survey_data, created_at, admin_reply_message_id "
            "FROM tickets WHERE tg_id = $1 AND status = 'open' ORDER BY created_at DESC",
            tg_id
        )
        return [dict(r) for r in rows]

    @classmethod
    async def close_ticket(cls, ticket_id: int) -> bool:
        """Закрывает тикет"""
        try:
            await cls.execute(
                "UPDATE tickets SET status = 'closed', closed_at = NOW() WHERE id = $1",
                ticket_id
            )
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка закрытия тикета: {e}")
            return False

    @classmethod
    async def update_ticket_admin_message(cls, ticket_id: int, message_id: int) -> bool:
        """Сохраняет ID сообщения админа в группе"""
        try:
            await cls.execute(
                "UPDATE tickets SET admin_reply_message_id = $1 WHERE id = $2",
                message_id, ticket_id
            )
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка обновления тикета: {e}")
            return False

    @classmethod
    async def append_ticket_message(cls, ticket_id: int, tg_id: int,
                                    sender: str, message_text: str) -> bool:
        """Store one message for the native app's existing support thread."""
        if sender not in ("user", "support") or not message_text.strip():
            return False
        try:
            row = await cls.fetchrow(
                "INSERT INTO support_ticket_messages (ticket_id, tg_id, sender, message_text) "
                "SELECT id, tg_id, $3, $4 FROM tickets "
                "WHERE id=$1 AND tg_id=$2 AND status='open' RETURNING id",
                ticket_id, tg_id, sender, message_text.strip(),
            )
            return row is not None
        except Exception as e:
            logger.error("[DB] Ошибка сохранения сообщения тикета: %s", e)
            return False

    @classmethod
    async def get_translation(cls, lang: str, key: str) -> Optional[str]:
        """Получает перевод по ключу"""
        row = await cls.fetchrow(
            "SELECT value FROM translations WHERE lang = $1 AND key = $2", lang, key
        )
        return row["value"] if row else None

    @classmethod
    async def get_all_translations(cls, lang: str) -> Dict[str, str]:
        """Получает все переводы для языка"""
        rows = await cls.fetch(
            "SELECT key, value FROM translations WHERE lang = $1", lang
        )
        return {row["key"]: row["value"] for row in rows}
