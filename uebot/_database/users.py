"""Users database operations."""

import hashlib
import hmac

from database_shared import (
    Dict,
    Optional,
    hashlib,
    logger,
    secrets,
)


AUTH_HASH_PREFIX = "sha256$"


def hash_auth_token(token: str) -> str:
    """Store only a deterministic digest of the user-facing bearer token."""
    normalized = str(token or "").strip().lower()
    return AUTH_HASH_PREFIX + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _auth_token_matches(token: str, stored: str) -> bool:
    normalized = str(token or "").strip().lower()
    if stored.startswith(AUTH_HASH_PREFIX):
        return hmac.compare_digest(hash_auth_token(normalized), stored)
    # Compatibility for one startup window before the migration reaches a row.
    return hmac.compare_digest(normalized, stored.lower())


class UsersMixin:
    @classmethod
    async def get_user(cls, tg_id: int) -> Optional[Dict]:
        """Получает пользователя по Telegram ID"""
        row = await cls.fetchrow(
            "SELECT tg_id, username, first_name, email, lang, ui_theme, role, access_type, "
            "auth_hash, sub_token, blocked_at, failed_attempts, registered_at, "
            "subscription_expires_at, trial_used_at, onboarding_completed_at, anchor_message_id, "
            "subscription_tariff_code, subscription_device_limit, "
            "subscription_unlimited_devices, subscription_bonus_devices, "
            "subscription_traffic_limit_bytes, subscription_traffic_used_bytes, "
            "subscription_traffic_used_rx_bytes, subscription_traffic_used_tx_bytes, "
            "subscription_traffic_period_started_at, subscription_started_at "
            "FROM tg_users WHERE tg_id = $1", tg_id
        )
        if row:
            return dict(row)
        return None

    @classmethod
    async def user_exists(cls, tg_id: int) -> bool:
        """Проверяет существование пользователя"""
        row = await cls.fetchrow("SELECT 1 FROM tg_users WHERE tg_id = $1", tg_id)
        return row is not None

    @classmethod
    async def get_channel_membership_check(cls, tg_id: int) -> Optional[bool]:
        """Возвращает свежий результат проверки канала, если он есть."""
        row = await cls.fetchrow(
            "SELECT is_member FROM channel_membership_checks "
            "WHERE tg_id = $1 AND checked_at > NOW() - INTERVAL '10 minutes'",
            tg_id,
        )
        return bool(row["is_member"]) if row else None

    @classmethod
    async def set_channel_membership_check(cls, tg_id: int, is_member: bool) -> None:
        """Сохраняет единичную проверку без создания записи пользователя."""
        await cls.execute(
            "INSERT INTO channel_membership_checks (tg_id, is_member, checked_at) "
            "VALUES ($1, $2, NOW()) "
            "ON CONFLICT (tg_id) DO UPDATE SET is_member = EXCLUDED.is_member, "
            "checked_at = EXCLUDED.checked_at",
            tg_id,
            is_member,
        )

    @classmethod
    async def register_user(cls, tg_id: int, username: str, first_name: str,
                           auth_hash: str, invite_code: str = None) -> bool:
        """Регистрирует нового пользователя"""
        try:
            sub_token = secrets.token_urlsafe(32)
            stored_auth_hash = hash_auth_token(auth_hash)
            await cls.execute(
                "INSERT INTO tg_users (tg_id, username, first_name, auth_hash, invite_code, "
                "registered_at, access_type, lang, role, sub_token, failed_attempts) "
                "VALUES ($1, $2, $3, $4, $5, NOW(), 'none', 'ru', 'user', $6, 0) "
                "ON CONFLICT (tg_id) DO NOTHING",
                tg_id, username, first_name, stored_auth_hash, invite_code, sub_token
            )
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка регистрации: {e}")
            return False

    @classmethod
    async def verify_auth_hash(cls, tg_id: int, input_key: str) -> bool:
        """Проверяет user-facing token against its stored digest."""
        user = await cls.get_user(tg_id)
        if not user or not user.get("auth_hash"):
            return False
        stored = str(user["auth_hash"])
        matched = _auth_token_matches(input_key, stored)
        if matched and not stored.startswith(AUTH_HASH_PREFIX):
            await cls.execute(
                "UPDATE tg_users SET auth_hash=$1 WHERE tg_id=$2 AND auth_hash=$3",
                hash_auth_token(input_key), tg_id, stored,
            )
        return matched

    @classmethod
    async def check_auth_by_hash(cls, input_key: str) -> Optional[Dict]:
        """Ищет пользователя по user-facing token для первого входа."""
        normalized = str(input_key or "").strip().lower()
        stored_digest = hash_auth_token(normalized)
        row = await cls.fetchrow(
            "SELECT tg_id, username, first_name, auth_hash, blocked_at, failed_attempts "
            "FROM tg_users WHERE auth_hash = $1", stored_digest
        )
        if row:
            return dict(row)

        # Compatibility fallback for a legacy raw row; successful use upgrades it.
        row = await cls.fetchrow(
            "SELECT tg_id, username, first_name, auth_hash, blocked_at, failed_attempts "
            "FROM tg_users WHERE auth_hash = $1", normalized
        )
        if row:
            result = dict(row)
            await cls.execute(
                "UPDATE tg_users SET auth_hash=$1 WHERE tg_id=$2 AND auth_hash=$3",
                stored_digest, result["tg_id"], normalized,
            )
            result["auth_hash"] = stored_digest
            return result
        return None

    @classmethod
    async def increment_failed_attempts(cls, tg_id: int) -> int:
        """Увеличивает счётчик неудачных попыток"""
        await cls.execute(
            "UPDATE tg_users SET failed_attempts = COALESCE(failed_attempts, 0) + 1 WHERE tg_id = $1",
            tg_id
        )
        row = await cls.fetchrow("SELECT failed_attempts FROM tg_users WHERE tg_id = $1", tg_id)
        return row["failed_attempts"] if row else 0

    @classmethod
    async def reset_failed_attempts(cls, tg_id: int):
        """Сбрасывает счётчик неудачных попыток"""
        await cls.execute("UPDATE tg_users SET failed_attempts = 0 WHERE tg_id = $1", tg_id)

    @classmethod
    async def block_user(cls, tg_id: int) -> bool:
        """Блокирует пользователя и отзывает его активные сессии/ключи в БД."""
        try:
            await cls.execute(
                "UPDATE tg_users SET blocked_at = NOW() WHERE tg_id = $1", tg_id
            )
            await cls.execute(
                "UPDATE clients SET is_active = 0 WHERE tg_id = $1", tg_id
            )
            try:
                await cls.execute(
                    "DELETE FROM tg_app_sessions WHERE tg_id = $1", tg_id
                )
            except Exception:
                pass
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка блокировки: {e}")
            return False

    @classmethod
    async def unblock_user(cls, tg_id: int) -> bool:
        """Разблокирует пользователя"""
        try:
            await cls.execute(
                "UPDATE tg_users SET blocked_at = NULL, failed_attempts = 0 WHERE tg_id = $1", tg_id
            )
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка разблокировки: {e}")
            return False

    @classmethod
    async def is_blocked(cls, tg_id: int) -> bool:
        """Проверяет заблокирован ли пользователь"""
        row = await cls.fetchrow("SELECT blocked_at FROM tg_users WHERE tg_id = $1", tg_id)
        return row is not None and row["blocked_at"] is not None

    @classmethod
    async def bind_tg_id_to_hash(cls, tg_id: int, auth_hash: str) -> bool:
        """Привязывает Telegram ID к существующему хешу"""
        try:
            await cls.execute(
                "UPDATE tg_users SET tg_id = $1 WHERE auth_hash IN ($2, $3) AND tg_id IS NULL",
                tg_id, hash_auth_token(auth_hash), str(auth_hash or "").strip().lower(),
            )
            return True
        except Exception as e:
            logger.error(f"[DB] Ошибка привязки: {e}")
            return False

    @classmethod
    async def update_language(cls, tg_id: int, lang: str) -> bool:
        """Обновляет язык пользователя"""
        try:
            await cls.execute(
                "UPDATE tg_users SET lang = $1 WHERE tg_id = $2",
                lang,
                tg_id,
            )
            return True
        except Exception as exc:
            logger.error("[DB] Ошибка обновления языка: %s", exc)
            return False

    @classmethod
    async def update_theme(cls, tg_id: int, theme: str) -> bool:
        """Сохраняет выбранную тему оформления пользователя."""
        try:
            await cls.execute(
                "UPDATE tg_users SET ui_theme = $1 WHERE tg_id = $2",
                theme,
                tg_id,
            )
            return True
        except Exception as exc:
            logger.error("[DB] Ошибка обновления темы: %s", exc)
            return False

    @classmethod
    async def get_user_theme(cls, tg_id: int) -> str:
        """Возвращает тему пользователя с безопасным значением по умолчанию."""
        row = await cls.fetchrow(
            "SELECT ui_theme FROM tg_users WHERE tg_id = $1",
            tg_id,
        )
        return row["ui_theme"] if row and row["ui_theme"] else "theme3"

    @classmethod
    async def get_last_bot_message_id(cls, tg_id: int) -> Optional[int]:
        """Возвращает сохранённое окно бота, в том числе после перезапуска."""
        row = await cls.fetchrow(
            "SELECT last_bot_message_id FROM tg_users WHERE tg_id = $1",
            tg_id,
        )
        return row["last_bot_message_id"] if row else None

    @classmethod
    async def set_last_bot_message_id(cls, tg_id: int, message_id: Optional[int]) -> None:
        """Сохраняет текущее окно без создания технического пользователя."""
        await cls.execute(
            "UPDATE tg_users SET last_bot_message_id = $1 WHERE tg_id = $2",
            message_id,
            tg_id,
        )

    @classmethod
    async def set_anchor_message_id(cls, tg_id: int, message_id: int) -> None:
        """Запоминает постоянный баннер, не участвующий в single-window UX."""
        await cls.execute(
            "UPDATE tg_users SET anchor_message_id=$2 WHERE tg_id=$1",
            tg_id,
            message_id,
        )

    @classmethod
    async def update_email(cls, tg_id: int, email: Optional[str]) -> bool:
        """Обновляет привязанный email пользователя (или очищает при None)."""
        clean = email.strip().lower() if email else None
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                if clean:
                    real_owner = await conn.fetchval(
                        "SELECT tg_id FROM tg_users "
                        "WHERE LOWER(email) = $1 AND tg_id != $2 AND tg_id < 100000000000 "
                        "LIMIT 1 FOR UPDATE",
                        clean,
                        tg_id,
                    )
                    if real_owner is not None:
                        return False
                    # Очищаем эту почту только у временных веб-аккаунтов (tg_id >= 100_000_000_000)
                    await conn.execute(
                        "UPDATE tg_users SET email = NULL "
                        "WHERE LOWER(email) = $1 AND tg_id != $2 AND tg_id >= 100000000000",
                        clean,
                        tg_id,
                    )
                res = await conn.execute(
                    "UPDATE tg_users SET email = $1 WHERE tg_id = $2",
                    clean,
                    tg_id,
                )
        return "UPDATE 1" in str(res)

    @classmethod
    async def get_latest_pending_email_code(
        cls,
        tg_id: int,
        purpose: str = "link",
    ) -> Optional[Dict]:
        """Возвращает последнюю активную запись верификации email для пользователя."""
        query = (
            "SELECT email, code FROM email_verification_codes "
            "WHERE tg_id = $1 AND purpose = $2 AND used_at IS NULL AND expires_at > NOW() "
            "ORDER BY id DESC LIMIT 1"
        )
        row = await cls.fetchrow(query, tg_id, purpose)
        return dict(row) if row else None

    @classmethod
    async def get_user_by_email(cls, email: str) -> Optional[Dict]:
        """Ищет пользователя по email."""
        if not email:
            return None
        row = await cls.fetchrow(
            "SELECT tg_id, username, first_name, email, lang, ui_theme, role, access_type, "
            "sub_token, blocked_at, subscription_expires_at "
            "FROM tg_users WHERE LOWER(email) = LOWER($1) AND blocked_at IS NULL",
            email.strip(),
        )
        return dict(row) if row else None

    @classmethod
    async def create_email_code(
        cls,
        email: str,
        code: str,
        tg_id: Optional[int] = None,
        purpose: str = "link",
        expires_minutes: int = 15,
    ) -> None:
        """Сохраняет одноразовый код подтверждения email."""
        clean_email = email.strip().lower()
        # Помечаем устаревшими старые неиспользованные коды для этого email и назначения
        await cls.execute(
            "UPDATE email_verification_codes SET used_at = NOW() "
            "WHERE LOWER(email) = $1 AND purpose = $2 AND used_at IS NULL",
            clean_email,
            purpose,
        )
        await cls.execute(
            "INSERT INTO email_verification_codes (email, code, tg_id, purpose, created_at, expires_at) "
            "VALUES ($1, $2, $3, $4, NOW(), NOW() + ($5 || ' minutes')::INTERVAL)",
            clean_email,
            code.strip(),
            tg_id,
            purpose,
            str(expires_minutes),
        )

    @classmethod
    async def verify_email_code(
        cls,
        email: str,
        code: str,
        purpose: str = "link",
        tg_id: Optional[int] = None,
    ) -> bool:
        """Проверяет одноразовый код подтверждения email."""
        clean_email = email.strip().lower()
        clean_code = code.strip()
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                if hasattr(conn, "fetchval"):
                    daily_failed = await conn.fetchval(
                        "SELECT COALESCE(SUM(attempts), 0) FROM email_verification_codes "
                        "WHERE LOWER(email) = $1 AND created_at > NOW() - INTERVAL '24 hours'",
                        clean_email,
                    )
                    if int(daily_failed or 0) >= 20:
                        return False
                row = await conn.fetchrow(
                    "SELECT id, attempts, code, tg_id FROM email_verification_codes "
                    "WHERE LOWER(email) = $1 AND purpose = $2 AND used_at IS NULL AND expires_at > NOW() "
                    "ORDER BY id DESC LIMIT 1 FOR UPDATE",
                    clean_email, purpose,
                )
                if not row or (tg_id is not None and row["tg_id"] != tg_id):
                    return False
                if row["attempts"] >= 5:
                    await conn.execute("UPDATE email_verification_codes SET used_at = NOW() WHERE id = $1", row["id"])
                    return False
                if not hmac.compare_digest(str(row["code"]).encode(), clean_code.encode()):
                    await conn.execute("UPDATE email_verification_codes SET attempts = attempts + 1 WHERE id = $1", row["id"])
                    return False
                await conn.execute("UPDATE email_verification_codes SET used_at = NOW() WHERE id = $1", row["id"])
                return True
