"""Clients database operations."""

from database_shared import (
    Dict,
    List,
    Optional,
    logger,
)


class ClientsMixin:
    @classmethod
    async def get_user_clients(cls, tg_id: int) -> List[Dict]:
        """Получает всех клиентов пользователя"""
        rows = await cls.fetch(
            "SELECT id, name, type, config, client_pubkey, ip_address, is_active, created_at "
            "FROM clients WHERE tg_id = $1 AND is_active = 1 ORDER BY type, id", tg_id
        )
        return [dict(r) for r in rows]

    @classmethod
    async def get_client_by_type(cls, tg_id: int, client_type: str) -> Optional[Dict]:
        """Получает клиент определённого типа"""
        row = await cls.fetchrow(
            "SELECT id, name, type, config, client_pubkey, ip_address, is_active "
            "FROM clients WHERE tg_id = $1 AND type = $2 AND is_active = 1 LIMIT 1",
            tg_id, client_type
        )
        if row:
            return dict(row)
        return None

    @classmethod
    async def create_client(cls, tg_id: int, name: str, client_type: str,
                           config: str, pubkey: str = "", ip: str = "") -> Optional[int]:
        """Создаёт или обновляет клиента (upsert по имени)"""
        try:
            row = await cls.fetchrow(
                "INSERT INTO clients (name, type, config, client_pubkey, ip_address, "
                "tg_id, is_active, created_at, first_seen) "
                "VALUES ($1, $2, $3, $4, $5, $6, 1, NOW(), 'never') "
                "ON CONFLICT (name) DO UPDATE SET "
                "config = EXCLUDED.config, client_pubkey = EXCLUDED.client_pubkey, "
                "ip_address = EXCLUDED.ip_address, is_active = 1 "
                "WHERE clients.tg_id = EXCLUDED.tg_id "
                "AND clients.type = EXCLUDED.type "
                "RETURNING id",
                name, client_type, config, pubkey, ip, tg_id
            )
            return row["id"] if row else None
        except Exception as e:
            logger.error(f"[DB] Ошибка создания клиента: {e}")
            from _database.core import _tx_conn
            if _tx_conn.get() is not None:
                raise
            return None

    @classmethod
    async def deactivate_client(cls, client_id: int) -> bool:
        """Деактивирует клиента"""
        try:
            await cls.execute("UPDATE clients SET is_active = 0 WHERE id = $1", client_id)
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка деактивации: {e}")
            from _database.core import _tx_conn
            if _tx_conn.get() is not None:
                raise
            return False

    @classmethod
    async def deactivate_user_clients(cls, tg_id: int, client_type: str = None) -> bool:
        """Деактивирует всех клиентов пользователя (или определённого типа)"""
        try:
            if client_type:
                await cls.execute(
                    "UPDATE clients SET is_active = 0 WHERE tg_id = $1 AND type = $2",
                    tg_id, client_type
                )
            else:
                await cls.execute(
                    "UPDATE clients SET is_active = 0 WHERE tg_id = $1", tg_id
                )
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка деактивации клиентов: {e}")
            from _database.core import _tx_conn
            if _tx_conn.get() is not None:
                raise
            return False

    @classmethod
    async def get_profiles(cls, protocol: str = None) -> List[Dict]:
        """Получает активные профили обхода"""
        if protocol:
            rows = await cls.fetch(
                "SELECT id, protocol, name, display_name, description, config_json, port "
                "FROM obfuscation_profiles WHERE protocol = $1 AND is_active = true ORDER BY id",
                protocol
            )
        else:
            rows = await cls.fetch(
                "SELECT id, protocol, name, display_name, description, config_json, port "
                "FROM obfuscation_profiles WHERE is_active = true ORDER BY protocol, id"
            )

        import json
        profiles = []
        for row in rows:
            profile = dict(row)
            try:
                profile["config"] = json.loads(profile["config_json"])
            except (json.JSONDecodeError, TypeError):
                profile["config"] = {}
            profiles.append(profile)
        return profiles

    @classmethod
    async def log_action(cls, tg_id: int, action_type: str, payload: str = ""):
        """Логирует действие пользователя"""
        try:
            await cls.execute(
                "INSERT INTO user_actions (tg_id, action_type, payload, timestamp) "
                "VALUES ($1, $2, $3, NOW())",
                tg_id, action_type, payload
            )
        except Exception as e:
            logger.error(f"[DB] Ошибка логирования: {e}")

    @classmethod
    async def get_recent_actions(cls, tg_id: int, limit: int = 10) -> List[Dict]:
        """Получает последние действия пользователя"""
        rows = await cls.fetch(
            "SELECT action_type, payload, timestamp FROM user_actions "
            "WHERE tg_id = $1 ORDER BY timestamp DESC LIMIT $2",
            tg_id, limit
        )
        return [dict(r) for r in rows]

    @classmethod
    async def get_start_source_stats(
        cls,
        tag: Optional[str] = None,
        limit: int = 30,
    ) -> List[Dict]:
        """Возвращает статистику переходов по рекламным меткам /start ad_* и src_*."""
        if tag:
            rows = await cls.fetch(
                "SELECT ua.payload AS tag, "
                "COUNT(*)::int AS clicks, "
                "COUNT(DISTINCT ua.tg_id)::int AS unique_users, "
                "COUNT(DISTINCT CASE WHEN u.access_type = 'paid' THEN ua.tg_id END)::int AS paid_users, "
                "MAX(ua.timestamp) AS last_seen "
                "FROM user_actions ua "
                "LEFT JOIN users u ON u.tg_id = ua.tg_id "
                "WHERE ua.action_type = 'start_source' AND ua.payload = $1 "
                "GROUP BY ua.payload",
                tag,
            )
        else:
            rows = await cls.fetch(
                "SELECT ua.payload AS tag, "
                "COUNT(*)::int AS clicks, "
                "COUNT(DISTINCT ua.tg_id)::int AS unique_users, "
                "COUNT(DISTINCT CASE WHEN u.access_type = 'paid' THEN ua.tg_id END)::int AS paid_users, "
                "MAX(ua.timestamp) AS last_seen "
                "FROM user_actions ua "
                "LEFT JOIN users u ON u.tg_id = ua.tg_id "
                "WHERE ua.action_type = 'start_source' AND COALESCE(ua.payload, '') <> '' "
                "GROUP BY ua.payload "
                "ORDER BY unique_users DESC, clicks DESC "
                "LIMIT $1",
                limit,
            )
        return [dict(r) for r in rows]
