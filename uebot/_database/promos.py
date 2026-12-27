"""Promos database operations."""

from database_shared import (
    Dict,
    List,
    PROMO_ATTEMPT_WINDOW_MINUTES,
    PROMO_MAX_FAILED_ATTEMPTS,
    PROMO_MAX_REWARD_MONTHS,
    _normalize_promo_code,
    logger,
)
from config import TARIFFS

# Промо-активация сама по себе выдаёт прокси-план (см. grants.issue_promo_plans).
# Для безлимитных подписок берём потолок панели (36 мес.) — продление
# идемпотентно, повторная активация продлит снова.
PROMO_PROXY_MAX_MONTHS = 36


class PromosMixin:
    @classmethod
    async def redeem_promo_code(cls, tg_id: int, raw_code: str) -> tuple[bool, str, int]:
        """Атомарно активирует существующий промокод один раз на пользователя.

        Третий элемент — срок наградного периода в месяцах (1–36) для
        автоматической выдачи плана прокси; 0, когда активации не было.
        """
        code = _normalize_promo_code(raw_code)
        if code is None:
            return False, "promo_invalid", 0

        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                # Блокировка пользователя сериализует попытки между воркерами
                # и не позволяет списать промокод на отсутствующую запись.
                user = await conn.fetchrow(
                    "SELECT tg_id FROM tg_users WHERE tg_id=$1 FOR UPDATE",
                    tg_id,
                )
                if not user:
                    return False, "promo_invalid", 0

                attempt = await conn.fetchrow(
                    "SELECT blocked_until > NOW() AS is_blocked "
                    "FROM promo_code_attempts WHERE tg_id=$1 FOR UPDATE",
                    tg_id,
                )
                if attempt and attempt["is_blocked"]:
                    return False, "promo_rate_limited", 0

                promo = await conn.fetchrow(
                    "SELECT id, reward_type, reward_value, reward_tariff_code, "
                    "discount_percent, expires_at, "
                    "max_uses, used_count, is_active "
                    "FROM promo_codes WHERE LOWER(code)=$1 "
                    "AND (expires_at IS NULL OR expires_at > NOW()) FOR UPDATE",
                    code,
                )
                if not promo or not promo["is_active"]:
                    return False, await cls._record_failed_promo_attempt(conn, tg_id), 0
                if promo["max_uses"] is not None and promo["used_count"] >= promo["max_uses"]:
                    # Не раскрываем, существует ли уже исчерпанный код.
                    return False, await cls._record_failed_promo_attempt(conn, tg_id), 0

                reward_type = promo["reward_type"]
                reward_value = promo["reward_value"]
                reward_tariff_code = promo["reward_tariff_code"]
                discount_percent = int(promo["discount_percent"] or 0)
                if reward_type == "months" and not (
                    isinstance(reward_value, int)
                    and 1 <= reward_value <= PROMO_MAX_REWARD_MONTHS
                ):
                    logger.error("Промокод id=%s содержит некорректную награду", promo["id"])
                    return False, "promo_invalid", 0
                if reward_type == "days" and not (
                    isinstance(reward_value, int) and 1 <= reward_value <= 365
                ):
                    logger.error("Промокод id=%s содержит некорректную награду", promo["id"])
                    return False, "promo_invalid", 0
                if reward_type in {"tariff", "trial_discount"}:
                    tariff = TARIFFS.get(str(reward_tariff_code or "").lower())
                    if not tariff:
                        logger.error("Промокод id=%s содержит некорректный тариф", promo["id"])
                        return False, "promo_invalid", 0
                elif reward_type not in {"months", "days", "unlimited", "discount"}:
                    logger.error("Промокод id=%s содержит неизвестный тип награды", promo["id"])
                    return False, "promo_invalid", 0

                redemption_id = await conn.fetchval(
                    "INSERT INTO promo_code_redemptions (promo_code_id, tg_id) "
                    "VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING id",
                    promo["id"], tg_id,
                )
                if redemption_id is None:
                    return False, "promo_already_used", 0

                if reward_type in {"discount", "trial_discount"}:
                    if (not 1 <= discount_percent <= 90 or promo["expires_at"] is None
                            or (reward_type == "trial_discount" and
                                (reward_tariff_code not in {"family", "ultra"}
                                 or reward_value != 14))):
                        logger.error("Промокод id=%s содержит некорректную скидку", promo["id"])
                        return False, "promo_invalid", 0
                    if reward_type == "trial_discount":
                        updated_user = await conn.fetchval(
                            "UPDATE tg_users SET access_type='premium', "
                            "subscription_expires_at=CASE WHEN access_type='premium' AND subscription_expires_at IS NULL "
                            "THEN NULL ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) "
                            "+ ($4::int * INTERVAL '1 day') END, subscription_tariff_code=$2, "
                            "subscription_device_limit=$3, subscription_traffic_limit_bytes=NULL, "
                            "subscription_unlimited_devices=FALSE, "
                            "subscription_traffic_used_bytes=0, subscription_traffic_used_rx_bytes=0, "
                            "subscription_traffic_used_tx_bytes=0, subscription_traffic_period_started_at=NOW(), "
                            "subscription_started_at=COALESCE(subscription_started_at, NOW()), "
                            "promo_discount_percent=$5, promo_discount_expires_at=$6 "
                            "WHERE tg_id=$1 RETURNING tg_id",
                            tg_id, reward_tariff_code, tariff["devices"], reward_value,
                            discount_percent, promo["expires_at"],
                        )
                        result_key = "promo_applied_trial_discount"
                        grant_months = 0
                    else:
                        updated_user = await conn.fetchval(
                            "UPDATE tg_users SET promo_discount_percent=$2, promo_discount_expires_at=$3 "
                            "WHERE tg_id=$1 RETURNING tg_id",
                            tg_id, discount_percent, promo["expires_at"],
                        )
                        result_key = "promo_applied_discount"
                        grant_months = 0
                elif reward_type == "unlimited":
                    updated_user = await conn.fetchval(
                        "UPDATE tg_users SET access_type='premium', subscription_expires_at=NULL, "
                        "subscription_tariff_code=NULL, subscription_device_limit=NULL, "
                        "subscription_traffic_limit_bytes=NULL, subscription_traffic_used_bytes=0, "
                        "subscription_traffic_used_rx_bytes=0, subscription_traffic_used_tx_bytes=0, "
                        "subscription_traffic_period_started_at=NOW() "
                        "WHERE tg_id=$1 RETURNING tg_id",
                        tg_id,
                    )
                    result_key = "promo_applied_unlimited"
                    grant_months = PROMO_PROXY_MAX_MONTHS
                elif reward_type == "tariff":
                    updated_user = await conn.fetchval(
                        "UPDATE tg_users SET access_type='premium', subscription_expires_at="
                        "CASE WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                        "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + "
                        "($4::int * INTERVAL '1 month') END, "
                        "subscription_tariff_code=$2, subscription_device_limit=$3, "
                        "subscription_traffic_limit_bytes=NULL, subscription_traffic_used_bytes=0, "
                        "subscription_traffic_used_rx_bytes=0, subscription_traffic_used_tx_bytes=0, "
                        "subscription_traffic_period_started_at=NOW(), "
                        "subscription_started_at=COALESCE(subscription_started_at, NOW()) "
                        "WHERE tg_id=$1 RETURNING tg_id",
                        tg_id,
                        reward_tariff_code,
                        tariff["devices"],
                        tariff["months"],
                    )
                    result_key = "promo_applied_tariff"
                    grant_months = min(PROMO_PROXY_MAX_MONTHS, max(1, int(tariff["months"])))
                elif reward_type == "days":
                    updated_user = await conn.fetchval(
                        "UPDATE tg_users SET access_type='premium', subscription_expires_at="
                        "CASE WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                        "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + "
                        "($2::int * INTERVAL '1 day') END "
                        "WHERE tg_id=$1 RETURNING tg_id",
                        tg_id, reward_value,
                    )
                    result_key = "promo_applied_days"
                    grant_months = max(1, -(-reward_value // 30))  # ceil(days/30)
                else:
                    updated_user = await conn.fetchval(
                        "UPDATE tg_users SET access_type='premium', subscription_expires_at="
                        "CASE WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                        "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + "
                        "($2::int * INTERVAL '1 month') END "
                        "WHERE tg_id=$1 RETURNING tg_id",
                        tg_id,
                        reward_value,
                    )
                    result_key = "promo_applied_months"
                    grant_months = min(PROMO_PROXY_MAX_MONTHS, reward_value)

                if updated_user is None:
                    # Исключение откатывает уже вставленную активацию.
                    raise RuntimeError("Пользователь исчез во время активации промокода")

                await conn.execute(
                    "UPDATE promo_codes SET used_count=used_count + 1 WHERE id=$1",
                    promo["id"],
                )
                await conn.execute("DELETE FROM promo_code_attempts WHERE tg_id=$1", tg_id)
                return True, result_key, grant_months

    @classmethod
    async def _record_failed_promo_attempt(cls, conn, tg_id: int) -> str:
        """Учитывает неудачу в БД, сохраняя лимит после рестартов и между воркерами."""
        is_blocked = await conn.fetchval(
            "INSERT INTO promo_code_attempts "
            "(tg_id, failed_count, window_started_at, blocked_until) "
            "VALUES ($1, 1, NOW(), NULL) "
            "ON CONFLICT (tg_id) DO UPDATE SET "
            "failed_count = CASE WHEN promo_code_attempts.window_started_at <= "
            "NOW() - ($2::double precision * INTERVAL '1 minute') THEN 1 "
            "ELSE promo_code_attempts.failed_count + 1 END, "
            "window_started_at = CASE WHEN promo_code_attempts.window_started_at <= "
            "NOW() - ($2::double precision * INTERVAL '1 minute') THEN NOW() "
            "ELSE promo_code_attempts.window_started_at END, "
            "blocked_until = CASE WHEN "
            "(CASE WHEN promo_code_attempts.window_started_at <= "
            "NOW() - ($2::double precision * INTERVAL '1 minute') THEN 1 "
            "ELSE promo_code_attempts.failed_count + 1 END) >= $3 "
            "THEN NOW() + ($2::double precision * INTERVAL '1 minute') ELSE NULL END "
            "RETURNING failed_count >= $3",
            tg_id,
            PROMO_ATTEMPT_WINDOW_MINUTES,
            PROMO_MAX_FAILED_ATTEMPTS,
        )
        return "promo_rate_limited" if is_blocked else "promo_invalid"

    @classmethod
    async def get_all_users(cls, filter_role: str = None) -> List[Dict]:
        """Получает всех пользователей (для рассылок)"""
        if filter_role:
            rows = await cls.fetch(
                "SELECT tg_id, username, first_name, role, access_type, lang "
                "FROM tg_users WHERE role = $1 AND blocked_at IS NULL", filter_role
            )
        else:
            rows = await cls.fetch(
                "SELECT tg_id, username, first_name, role, access_type, lang "
                "FROM tg_users WHERE blocked_at IS NULL"
            )
        return [dict(r) for r in rows]
