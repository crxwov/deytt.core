"""Database operations for notifications, device alerts, and quality poll feedback."""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

from database_shared import *  # noqa: F401,F403


class NotificationsMixin:
    @classmethod
    async def record_notification(
        cls, tg_id: int, notification_type: str, entity_key: str
    ) -> bool:
        """Записывает факт отправки уведомления с защитой от дублирования."""
        try:
            row = await cls.fetchrow(
                """
                INSERT INTO sent_notifications (tg_id, notification_type, entity_key, sent_at)
                VALUES ($1, $2, $3, NOW())
                ON CONFLICT (tg_id, notification_type, entity_key) DO NOTHING
                RETURNING id
                """,
                tg_id,
                notification_type,
                str(entity_key),
            )
            return row is not None
        except Exception as exc:
            logger.error("[DB] Ошибка записи уведомления (%s, %s): %s", tg_id, notification_type, exc)
            return False

    @classmethod
    async def was_notification_sent(
        cls, tg_id: int, notification_type: str, entity_key: str
    ) -> bool:
        """Проверяет, было ли уже отправлено такое уведомление."""
        row = await cls.fetchrow(
            """
            SELECT 1 FROM sent_notifications
            WHERE tg_id = $1 AND notification_type = $2 AND entity_key = $3
            LIMIT 1
            """,
            tg_id,
            notification_type,
            str(entity_key),
        )
        return row is not None

    @classmethod
    async def record_quality_feedback(
        cls,
        tg_id: int,
        rating: int,
        country: Optional[str] = None,
        protocol: Optional[str] = None,
        comment: Optional[str] = None,
    ) -> Optional[int]:
        """Сохраняет отзыв еженедельного опроса качества сети."""
        try:
            row = await cls.fetchrow(
                """
                INSERT INTO network_quality_feedback (tg_id, rating, country, protocol, comment, created_at)
                VALUES ($1, $2, $3, $4, $5, NOW())
                RETURNING id
                """,
                tg_id,
                rating,
                country,
                protocol,
                comment,
            )
            return int(row["id"]) if row else None
        except Exception as exc:
            logger.error("[DB] Ошибка сохранения отзыва качества сети от %s: %s", tg_id, exc)
            return None

    @classmethod
    async def get_user_platforms(cls, tg_id: int) -> Set[str]:
        """Возвращает набор используемых платформ пользователя (android, windows, ios и т.д.)."""
        platforms: Set[str] = set()
        try:
            device_rows = await cls.fetch(
                "SELECT DISTINCT LOWER(COALESCE(device_os, '')) AS os FROM happ_devices WHERE tg_id = $1",
                tg_id,
            )
            for r in device_rows:
                val = (r.get("os") or "").strip().lower()
                if "android" in val:
                    platforms.add("android")
                elif "win" in val:
                    platforms.add("windows")
                elif "ios" in val or "iphone" in val or "ipad" in val:
                    platforms.add("ios")
                elif "mac" in val or "darwin" in val:
                    platforms.add("macos")
                elif "linux" in val:
                    platforms.add("linux")

            # Проверка истории событий клиентов deytt./connect если таблица существует
            event_rows = await cls.fetch(
                """
                SELECT DISTINCT LOWER(COALESCE(platform, '')) AS platform
                FROM app_client_events WHERE tg_id = $1
                """,
                tg_id,
            )
            for r in event_rows:
                val = (r.get("platform") or "").strip().lower()
                if "android" in val:
                    platforms.add("android")
                elif "win" in val:
                    platforms.add("windows")
        except Exception as exc:
            logger.debug("[DB] get_user_platforms tg_id=%s: %s", tg_id, exc)

        return platforms

    @classmethod
    async def get_new_happ_devices_for_alert(cls, hours: int = 2) -> List[Dict]:
        """Находит устройства, подключенные за последние hours часов, по которым еще не было алерта."""
        try:
            rows = await cls.fetch(
                """
                SELECT h.id, h.tg_id, h.hwid, h.device_model, h.device_os, h.first_seen,
                       u.subscription_device_limit, u.subscription_unlimited_devices, u.subscription_bonus_devices
                FROM happ_devices h
                JOIN tg_users u ON u.tg_id = h.tg_id
                WHERE h.first_seen >= NOW() - make_interval(hours => $1)
                  AND NOT EXISTS (
                      SELECT 1 FROM sent_notifications n
                      WHERE n.tg_id = h.tg_id
                        AND n.notification_type = 'new_device'
                        AND n.entity_key = h.hwid
                  )
                ORDER BY h.id ASC
                LIMIT 25
                """,
                hours,
            )
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.error("[DB] get_new_happ_devices_for_alert: %s", exc)
            return []

    @classmethod
    async def get_inactive_happ_devices_for_alert(cls, days: int = 30) -> List[Dict]:
        """Находит устройства, не выходившие в сеть более days дней."""
        try:
            rows = await cls.fetch(
                """
                SELECT h.id, h.tg_id, h.hwid, h.device_model, h.device_os, h.last_seen
                FROM happ_devices h
                WHERE h.last_seen < NOW() - make_interval(days => $1)
                  AND h.blocked_at IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM sent_notifications n
                      WHERE n.tg_id = h.tg_id
                        AND n.notification_type = 'inactive_device_30d'
                        AND n.entity_key = h.hwid
                  )
                ORDER BY h.id ASC
                LIMIT 25
                """,
                days,
            )
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.error("[DB] get_inactive_happ_devices_for_alert: %s", exc)
            return []

    @classmethod
    async def get_users_for_expiration_alerts(cls) -> List[Dict]:
        """Возвращает пользователей с истекающими подписками и триалами."""
        try:
            rows = await cls.fetch(
                """
                SELECT tg_id, access_type, subscription_expires_at, lang, trial_used_at
                FROM tg_users
                WHERE blocked_at IS NULL
                  AND subscription_expires_at IS NOT NULL
                  AND (
                      -- Истекает через 3 дня (между 71 и 73 ч)
                      (subscription_expires_at BETWEEN NOW() + INTERVAL '71 hours' AND NOW() + INTERVAL '73 hours')
                      -- Истекает через 24 часа (между 23 и 25 ч; для триала только если активирован ранее)
                      OR (
                          subscription_expires_at BETWEEN NOW() + INTERVAL '23 hours' AND NOW() + INTERVAL '25 hours'
                          AND (access_type != 'trial' OR (trial_used_at IS NOT NULL AND trial_used_at <= NOW() - INTERVAL '12 hours'))
                      )
                      -- Истекает через 3 часа (для триала, между 2.5 и 3.5 ч)
                      OR (access_type = 'trial' AND subscription_expires_at BETWEEN NOW() + INTERVAL '2.5 hours' AND NOW() + INTERVAL '3.5 hours')
                      -- Истекло недавно (в последние 2 часа)
                      OR (subscription_expires_at BETWEEN NOW() - INTERVAL '2 hours' AND NOW())
                  )
                LIMIT 100
                """
            )
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.error("[DB] get_users_for_expiration_alerts: %s", exc)
            return []

    @classmethod
    async def get_active_users_for_poll(cls, limit: int = 500) -> List[Dict]:
        """Возвращает пользователей с активным доступом для еженедельного опроса качества сети."""
        try:
            rows = await cls.fetch(
                """
                SELECT tg_id, lang
                FROM tg_users
                WHERE blocked_at IS NULL
                  AND access_type IN ('premium', 'trial')
                  AND (subscription_expires_at IS NULL OR subscription_expires_at > NOW())
                ORDER BY last_activity DESC NULLS LAST
                LIMIT $1
                """,
                limit,
            )
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.error("[DB] get_active_users_for_poll: %s", exc)
            return []
