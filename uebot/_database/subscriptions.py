"""Subscriptions database operations."""

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from database_shared import (
    Dict,
    List,
    Optional,
    datetime,
    logger,
    re,
    secrets,
)
from config import TARIFFS
from subscription_limits import subscription_device_limit
from tariff_catalog import resolve_effective_device_limit


OPTIONAL_USER_DELETE_QUERIES = {
    "feedback": "DELETE FROM feedback WHERE tg_id::bigint=$1",
    "user_logs": "DELETE FROM user_logs WHERE tg_id::bigint=$1",
    "tg_app_sessions": "DELETE FROM tg_app_sessions WHERE tg_id=$1",
    "deytt_app_devices": "DELETE FROM deytt_app_devices WHERE tg_id=$1",
}


class SubscriptionsMixin:
    @classmethod
    async def get_tariff_price_catalog(cls) -> dict | None:
        if cls._pool is None:
            return None
        row = await cls.fetchrow(
            "SELECT prices FROM tariff_price_catalog WHERE singleton=TRUE"
        )
        if not row:
            return None
        prices = row["prices"]
        if isinstance(prices, str):
            try:
                prices = json.loads(prices)
            except json.JSONDecodeError:
                return None
        return prices if isinstance(prices, dict) else None

    @classmethod
    async def create_checkout_quote(
        cls, tg_id: int, purchase_code: str, purchase: dict, provider: str,
    ) -> str:
        if provider not in {"stars", "platega"}:
            raise ValueError("unsupported checkout provider")
        if not purchase_code or len(purchase_code) > 160:
            raise ValueError("invalid purchase code")
        if not isinstance(purchase, dict) or not isinstance(purchase.get("tariff"), dict):
            raise ValueError("invalid purchase snapshot")
        quote_id = secrets.token_urlsafe(18)
        snapshot = json.dumps(purchase, separators=(",", ":"), allow_nan=False)
        await cls.execute(
            "INSERT INTO checkout_quotes "
            "(quote_id, tg_id, provider, purchase_code, purchase_snapshot) "
            "VALUES ($1, $2, $3, $4, $5)",
            quote_id, tg_id, provider, purchase_code, snapshot,
        )
        return quote_id

    @classmethod
    async def get_checkout_quote(
        cls, quote_id: str, tg_id: int, provider: str,
    ) -> dict | None:
        if (
            provider not in {"stars", "platega"}
            or not re.fullmatch(r"[A-Za-z0-9_-]{16,32}", quote_id or "")
        ):
            return None
        row = await cls.fetchrow(
            "SELECT purchase_code, purchase_snapshot FROM checkout_quotes "
            "WHERE quote_id=$1 AND tg_id=$2 AND provider=$3",
            quote_id, tg_id, provider,
        )
        if not row:
            return None
        purchase = row["purchase_snapshot"]
        if isinstance(purchase, str):
            try:
                purchase = json.loads(purchase)
            except json.JSONDecodeError:
                return None
        if not isinstance(purchase, dict) or not isinstance(purchase.get("tariff"), dict):
            return None
        purchase_code = row["purchase_code"]
        if not isinstance(purchase_code, str) or not purchase_code:
            return None
        return {"purchase_code": purchase_code, "purchase": purchase}

    @classmethod
    async def record_unmatched_paid_payment(
        cls, tg_id: int, charge_id: str, paid_amount: Decimal | int,
        currency: str, issue: str, checkout_quote_id: str | None = None,
    ) -> bool:
        paid_amount = Decimal(str(paid_amount))
        if not paid_amount.is_finite() or paid_amount <= 0:
            raise ValueError("invalid paid amount")
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                inserted = await conn.fetchval(
                    "INSERT INTO payments "
                    "(tg_id, telegram_charge_id, tariff_code, stars_amount, paid_amount, "
                    "currency, checkout_quote_id, entitlement_status, entitlement_issue) "
                    "VALUES ($1, $2, 'unknown', 0, $3, $4, $5, 'needs_review', $6) "
                    "ON CONFLICT (telegram_charge_id) DO NOTHING RETURNING id",
                    tg_id, charge_id, paid_amount, currency, checkout_quote_id, issue[:48],
                )
                return inserted is not None

    @classmethod
    async def get_sub_token(cls, tg_id: int) -> Optional[str]:
        """Получает токен подписки пользователя"""
        row = await cls.fetchrow("SELECT sub_token FROM tg_users WHERE tg_id = $1", tg_id)
        return row["sub_token"] if row and row["sub_token"] else None

    @classmethod
    async def regenerate_sub_token(cls, tg_id: int) -> Optional[str]:
        """Генерирует новый токен подписки"""
        new_token = secrets.token_urlsafe(32)
        await cls.execute(
            "UPDATE tg_users SET sub_token = $1 WHERE tg_id = $2", new_token, tg_id
        )
        return new_token

    @classmethod
    async def get_happ_devices(cls, tg_id: int, limit: int = 10) -> List[Dict]:
        """Возвращает устройства happ, которые обновляли подписку пользователя."""
        rows = await cls.fetch(
            "SELECT id, hwid, device_os, os_version, device_model, user_agent, "
            "first_seen, last_seen, blocked_at FROM happ_devices WHERE tg_id = $1 "
            "ORDER BY last_seen DESC LIMIT $2",
            tg_id,
            max(1, min(limit, 25)),
        )
        return [dict(row) for row in rows]

    @classmethod
    async def block_happ_device(cls, tg_id: int, device_id: int) -> bool:
        """Блокирует устройство владельца до следующего обновления подписки."""
        row = await cls.fetchrow(
            "UPDATE happ_devices SET blocked_at=COALESCE(blocked_at, NOW()) "
            "WHERE id=$1 AND tg_id=$2 RETURNING id",
            device_id,
            tg_id,
        )
        return row is not None

    deactivate_happ_device = block_happ_device

    @classmethod
    async def disconnect_happ_device(cls, tg_id: int, device_id: int) -> bool:
        """Удаляет устройство из happ_devices, освобождая слот устройства."""
        row = await cls.fetchrow(
            "DELETE FROM happ_devices WHERE id=$1 AND tg_id=$2 RETURNING id",
            device_id,
            tg_id,
        )
        return row is not None

    @classmethod
    async def restore_happ_device(cls, tg_id: int, device_id: int) -> str:
        """Снимает блокировку устройства владельца с проверкой лимита слотов."""
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                user = await conn.fetchrow(
                    "SELECT subscription_device_limit, subscription_unlimited_devices, "
                    "subscription_tariff_code, subscription_expires_at, blocked_at, subscription_bonus_devices "
                    "FROM tg_users WHERE tg_id=$1 FOR UPDATE",
                    tg_id,
                )
                if user is None:
                    return "not_found"
                if user["blocked_at"] is not None:
                    return "account_blocked"

                device = await conn.fetchrow(
                    "SELECT id, blocked_at FROM happ_devices "
                    "WHERE id=$1 AND tg_id=$2 FOR UPDATE",
                    device_id,
                    tg_id,
                )
                if device is None:
                    return "not_found"
                if device["blocked_at"] is None:
                    return "already_active"

                limit = resolve_effective_device_limit(dict(user), TARIFFS)
                active_count = await conn.fetchval(
                    "SELECT COUNT(*) FROM happ_devices "
                    "WHERE tg_id=$1 AND blocked_at IS NULL",
                    tg_id,
                )
                if limit is not None and int(active_count or 0) >= limit:
                    return "device_limit_reached"

                restored = await conn.fetchrow(
                    "UPDATE happ_devices SET blocked_at=NULL "
                    "WHERE id=$1 AND tg_id=$2 RETURNING id",
                    device_id,
                    tg_id,
                )
                return "restored" if restored is not None else "not_found"

    @classmethod
    async def ensure_sales_user(
        cls,
        tg_id: int,
        username: str,
        first_name: str,
        referrer_tg_id: Optional[int] = None,
    ) -> bool:
        """Создаёт пользователя и сохраняет первую реферальную атрибуцию."""
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                inserted = await conn.fetchval(
                    "INSERT INTO tg_users (tg_id, username, first_name, access_type, lang, role, sub_token) "
                    "VALUES ($1, $2, $3, 'none', 'ru', 'user', $4) "
                    "ON CONFLICT (tg_id) DO NOTHING RETURNING tg_id",
                    tg_id, username, first_name, secrets.token_urlsafe(32),
                )
                if inserted is None:
                    await conn.execute(
                        "UPDATE tg_users SET username=$2, first_name=$3 WHERE tg_id=$1",
                        tg_id, username, first_name,
                    )
                if referrer_tg_id and referrer_tg_id != tg_id:
                    await conn.execute(
                        "INSERT INTO referrals (inviter_tg_id, invitee_tg_id) "
                        "SELECT inviter.tg_id, invitee.tg_id FROM tg_users AS inviter, tg_users AS invitee "
                        "WHERE inviter.tg_id=$1 AND invitee.tg_id=$2 "
                        "AND NOT EXISTS ("
                        "    SELECT 1 FROM user_claim_history h "
                        "    WHERE h.tg_id=$2 AND h.referral_rewarded_at IS NOT NULL"
                        ") "
                        "ON CONFLICT (invitee_tg_id) DO NOTHING",
                        referrer_tg_id, tg_id,
                    )
                return inserted is not None

    @classmethod
    async def count_referrals(cls, tg_id: int) -> int:
        """Возвращает число уникальных пользователей, приглашённых владельцем."""
        row = await cls.fetchrow(
            "SELECT COUNT(*) AS count FROM referrals WHERE inviter_tg_id=$1", tg_id
        )
        return int(row["count"] or 0) if row else 0

    @classmethod
    async def grant_default_access(cls, tg_id: int) -> None:
        """Новый публичный flow: пользователь получает активный доступ без ввода ключа."""
        await cls.execute(
            "UPDATE tg_users SET access_type='premium', subscription_expires_at=NULL "
            "WHERE tg_id=$1 AND blocked_at IS NULL",
            tg_id,
        )

    @classmethod
    async def forget_user_profile(cls, tg_id: int) -> None:
        """Необратимо удаляет профиль и все связанные пользовательские данные."""
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO user_claim_history (tg_id, trial_claimed_at, referral_rewarded_at, first_paid_at)
                    SELECT u.tg_id, u.trial_used_at, r.rewarded_at,
                           (SELECT MIN(p.created_at) FROM payments p WHERE p.tg_id = u.tg_id)
                    FROM tg_users u
                    LEFT JOIN referrals r ON r.invitee_tg_id = u.tg_id
                    WHERE u.tg_id = $1
                      AND (
                          u.trial_used_at IS NOT NULL
                          OR r.rewarded_at IS NOT NULL
                          OR EXISTS (SELECT 1 FROM payments p WHERE p.tg_id = u.tg_id)
                      )
                    ON CONFLICT (tg_id) DO UPDATE SET
                        trial_claimed_at = COALESCE(user_claim_history.trial_claimed_at, EXCLUDED.trial_claimed_at),
                        referral_rewarded_at = COALESCE(user_claim_history.referral_rewarded_at, EXCLUDED.referral_rewarded_at),
                        first_paid_at = COALESCE(user_claim_history.first_paid_at, EXCLUDED.first_paid_at)
                    """,
                    tg_id,
                )
                await conn.execute("DELETE FROM happ_devices WHERE tg_id=$1", tg_id)
                await conn.execute("DELETE FROM payments WHERE tg_id=$1", tg_id)
                await conn.execute("DELETE FROM clients WHERE tg_id=$1", tg_id)
                await conn.execute("DELETE FROM tickets WHERE tg_id=$1", tg_id)
                await conn.execute("DELETE FROM user_actions WHERE tg_id=$1", tg_id)
                optional_rows = await conn.fetch(
                    """SELECT DISTINCT table_name FROM information_schema.columns
                       WHERE table_schema='public' AND column_name='tg_id'
                         AND table_name IN ('feedback', 'user_logs', 'tg_app_sessions', 'deytt_app_devices')"""
                )
                for row in optional_rows:
                    query = OPTIONAL_USER_DELETE_QUERIES.get(row["table_name"])
                    if query:
                        await conn.execute(query, tg_id)
                await conn.execute("DELETE FROM tg_users WHERE tg_id=$1", tg_id)

    @classmethod
    async def mark_onboarding_completed(cls, tg_id: int) -> None:
        await cls.execute(
            "UPDATE tg_users SET onboarding_completed_at = COALESCE(onboarding_completed_at, NOW()) "
            "WHERE tg_id = $1",
            tg_id,
        )

    @classmethod
    async def is_subscription_active(cls, tg_id: int) -> bool:
        row = await cls.fetchrow(
            "SELECT access_type, subscription_expires_at, blocked_at FROM tg_users WHERE tg_id=$1", tg_id
        )
        if not row or row["blocked_at"] is not None or row["access_type"] not in {"trial", "premium"}:
            return False
        expires_at = row["subscription_expires_at"]
        return expires_at is None or expires_at > datetime.utcnow()

    @classmethod
    async def activate_trial(cls, tg_id: int, days: int) -> bool:
        result = await cls.execute(
            """
            WITH claim AS (
                INSERT INTO user_claim_history (tg_id, trial_claimed_at)
                VALUES ($1, NOW())
                ON CONFLICT (tg_id) DO UPDATE
                SET trial_claimed_at = NOW()
                WHERE user_claim_history.trial_claimed_at IS NULL
                RETURNING tg_id
            )
            UPDATE tg_users SET access_type='trial', trial_used_at=NOW(),
            subscription_expires_at=NOW() + ($2::text || ' days')::interval
            FROM claim
            WHERE tg_users.tg_id=claim.tg_id AND tg_users.trial_used_at IS NULL
            """,
            tg_id, str(days),
        )
        return result.endswith(" 1")

    @classmethod
    async def activate_paid_subscription(cls, tg_id: int, months: int) -> None:
        """Продлевает срок от текущего окончания либо от настоящего момента."""
        await cls.execute(
            "UPDATE tg_users SET access_type='premium', subscription_expires_at="
            "GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + ($2::text || ' months')::interval "
            "WHERE tg_id=$1",
            tg_id, str(months),
        )

    @classmethod
    async def record_paid_subscription(cls, tg_id: int, charge_id: str, tariff_code: str,
                                       stars_amount: int, months: int, *,
                                       device_limit: int | None = None,
                                       preserve_expiry: bool = False,
                                       device_upgrade: tuple[int, int] | None = None,
                                       operation_id: str | None = None,
                                       checkout_quote_id: str | None = None,
                                       grant_awg_months: int | None = None,
                                       grant_awg_quota_gb: int | None = None,
                                       grant_proxy_months: int | None = None,
                                       grant_proxy_quota_gb: int | None = None) -> bool:
        """Записывает платёж и продлевает доступ ровно один раз по charge id."""
        return await cls._record_paid_subscription(
            tg_id, charge_id, tariff_code, stars_amount, months,
            device_limit=device_limit, preserve_expiry=preserve_expiry,
            device_upgrade=device_upgrade,
            operation_id=operation_id, checkout_quote_id=checkout_quote_id,
            grant_awg_months=grant_awg_months,
            grant_awg_quota_gb=grant_awg_quota_gb,
            grant_proxy_months=grant_proxy_months,
            grant_proxy_quota_gb=grant_proxy_quota_gb,
        )

    @classmethod
    async def record_external_paid_subscription(
        cls, tg_id: int, transaction_id: str, tariff_code: str,
        amount: int, months: int, *, device_limit: int | None = None,
        preserve_expiry: bool = False,
        device_upgrade: tuple[int, int] | None = None,
        paid_amount: Decimal | int | None = None, currency: str = "RUB",
        operation_id: str | None = None,
        checkout_quote_id: str | None = None,
        grant_awg_months: int | None = None,
        grant_awg_quota_gb: int | None = None,
        grant_proxy_months: int | None = None,
        grant_proxy_quota_gb: int | None = None,
    ) -> bool:
        """Записывает внешний платёж, используя тот же идемпотентный контракт."""
        return await cls._record_paid_subscription(
            tg_id, f"platega:{transaction_id}", tariff_code, amount, months,
            device_limit=device_limit, preserve_expiry=preserve_expiry,
            device_upgrade=device_upgrade,
            paid_amount=paid_amount, currency=currency,
            operation_id=operation_id, checkout_quote_id=checkout_quote_id,
            grant_awg_months=grant_awg_months,
            grant_awg_quota_gb=grant_awg_quota_gb,
            grant_proxy_months=grant_proxy_months,
            grant_proxy_quota_gb=grant_proxy_quota_gb,
        )

    @classmethod
    async def revoke_external_paid_subscription(cls, transaction_id: str) -> int | None:
        """Revokes an external payment only when it is still the current entitlement.

        Later payments or a changed tariff are deliberately left untouched: their
        entitlement cannot be safely reconstructed from a chargeback callback.
        """
        charge_id = f"platega:{transaction_id}"
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                # Take the same owner row lock as purchases before checking for newer payments.
                await conn.execute(
                    "SELECT u.tg_id FROM tg_users u JOIN payments p ON p.tg_id=u.tg_id "
                    "WHERE p.telegram_charge_id=$1 FOR UPDATE OF u",
                    charge_id,
                )
                tg_id = await conn.fetchval(
                    """
                    WITH original AS (
                        SELECT id, tg_id, tariff_code, entitlement_status, reversed_at,
                               reversal_cleanup_pending
                        FROM payments WHERE telegram_charge_id=$1 FOR UPDATE
                    ), canceled_awg AS (
                        UPDATE awg_grant_outbox SET state='canceled', updated_at=NOW()
                        WHERE operation_id=$1 AND state='pending' AND EXISTS (SELECT 1 FROM original)
                    ), canceled_proxy AS (
                        UPDATE proxy_grant_outbox SET state='canceled', updated_at=NOW()
                        WHERE operation_id=$1 AND state='pending' AND EXISTS (SELECT 1 FROM original)
                    ), current_payment AS (
                        SELECT o.* FROM original o
                        WHERE o.entitlement_status='recorded'
                          AND NOT EXISTS (
                              SELECT 1 FROM payments AS newer
                              WHERE newer.tg_id=o.tg_id AND newer.id>o.id
                                AND newer.entitlement_status IN ('recorded', 'unknown')
                                AND newer.reversed_at IS NULL
                          )
                    ), revoked AS (
                        UPDATE tg_users AS u
                        SET access_type='none', subscription_tariff_code=NULL,
                            subscription_device_limit=NULL,
                            subscription_expires_at=NOW()
                        FROM current_payment AS p
                        WHERE u.tg_id=p.tg_id AND u.access_type='premium'
                          AND u.subscription_tariff_code=p.tariff_code AND p.reversed_at IS NULL
                          AND EXISTS (SELECT 1 FROM awg_grant_outbox WHERE operation_id=$1)
                          AND NOT EXISTS (
                              SELECT 1 FROM payments AS prior
                              JOIN awg_grant_outbox g ON g.operation_id=prior.telegram_charge_id
                              WHERE prior.tg_id=p.tg_id AND prior.id<p.id AND prior.reversed_at IS NULL
                          )
                        RETURNING u.tg_id
                    ), cleanup AS (
                        SELECT p.tg_id FROM current_payment AS p
                        WHERE (
                            EXISTS (SELECT 1 FROM revoked)
                            OR (p.reversal_cleanup_pending AND EXISTS (
                                SELECT 1 FROM tg_users u WHERE u.tg_id=p.tg_id AND u.access_type='none'
                            ))
                        )
                        AND NOT EXISTS (
                            SELECT 1 FROM awg_plans a
                            LEFT JOIN awg_issue_requests req ON req.request_key=$1 AND req.state='done'
                            WHERE a.tg_id=p.tg_id AND a.status='active' AND NOT COALESCE((
                                req.response->'plan'->>'extended'='false'
                                AND req.response->'plan'->>'plan_id'=a.id::text
                                AND req.response->'plan'->>'quota_bytes'=a.quota_bytes::text
                                AND (req.response->'plan'->>'expires_at')::timestamp
                                    IS NOT DISTINCT FROM a.expires_at
                            ), FALSE)
                        )
                        AND NOT EXISTS (
                            SELECT 1 FROM proxy_plans a
                            LEFT JOIN proxy_issue_requests req ON req.request_key=$1 AND req.state='done'
                            WHERE a.tg_id=p.tg_id AND a.status='active' AND NOT COALESCE((
                                req.response->'issued'->>'extended'='false'
                                AND req.response->'issued'->>'plan_id'=a.id::text
                                AND req.response->'issued'->>'quota_bytes'=a.quota_bytes::text
                                AND (req.response->'issued'->>'expires_at')::timestamp
                                    IS NOT DISTINCT FROM a.expires_at
                            ), FALSE)
                        )
                    ), reversed AS (
                        UPDATE payments p
                        SET reversed_at=COALESCE(p.reversed_at, NOW()),
                            reversal_cleanup_pending=EXISTS (SELECT 1 FROM cleanup),
                            entitlement_issue=CASE
                                WHEN o.entitlement_status='recorded'
                                  AND (o.reversed_at IS NULL OR o.reversal_cleanup_pending)
                                  AND NOT EXISTS (SELECT 1 FROM cleanup)
                                THEN COALESCE(p.entitlement_issue, 'reversal_requires_review')
                                ELSE p.entitlement_issue
                            END
                        FROM original o WHERE p.id=o.id
                    )
                    SELECT tg_id FROM cleanup
                    """,
                    charge_id,
                )
                return tg_id

    @classmethod
    async def complete_external_paid_reversal(cls, transaction_id: str) -> None:
        await cls.execute(
            "UPDATE payments SET reversal_cleanup_pending=FALSE WHERE telegram_charge_id=$1",
            f"platega:{transaction_id}",
        )

    @classmethod
    async def _record_paid_subscription(
        cls, tg_id: int, charge_id: str, tariff_code: str,
        amount: int, months: int, *, device_limit: int | None = None,
        preserve_expiry: bool = False, paid_amount: Decimal | int | None = None,
        device_upgrade: tuple[int, int] | None = None,
        currency: str = "XTR", operation_id: str | None = None,
        checkout_quote_id: str | None = None,
        grant_awg_months: int | None = None,
        grant_awg_quota_gb: int | None = None,
        grant_proxy_months: int | None = None,
        grant_proxy_quota_gb: int | None = None,
    ) -> bool:
        paid_amount = Decimal(str(amount if paid_amount is None else paid_amount))
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                inserted = await conn.fetchval(
                    "INSERT INTO payments (tg_id, telegram_charge_id, tariff_code, stars_amount, "
                    "paid_amount, currency, checkout_quote_id) VALUES ($1, $2, $3, $4, $5, $6, $7) "
                    "ON CONFLICT (telegram_charge_id) DO NOTHING RETURNING id",
                    tg_id, charge_id, tariff_code, amount, paid_amount, currency,
                    checkout_quote_id,
                )
                if inserted is None:
                    return False

                # Security B4: Atomic row lock on owner to prevent device limit hijacking across durations
                if hasattr(conn, "fetchrow"):
                    owner = await conn.fetchrow(
                        "SELECT access_type, subscription_expires_at, subscription_device_limit, "
                        "subscription_tariff_code, subscription_unlimited_devices "
                        "FROM tg_users WHERE tg_id=$1 FOR UPDATE", tg_id,
                    )
                    if not owner:
                        await conn.execute(
                            "UPDATE payments SET entitlement_status=$2, entitlement_issue=$3 WHERE id=$1",
                            inserted, "needs_review", "user_missing",
                        )
                        return False
                    if owner:
                        exp = owner.get("subscription_expires_at")
                        if exp:
                            now_utc = datetime.now(timezone.utc)
                            if getattr(exp, "tzinfo", None) is None:
                                exp = exp.replace(tzinfo=timezone.utc)
                            is_active_sub = (owner.get("access_type") == "premium" and exp > now_utc)
                        else:
                            is_active_sub = (owner.get("access_type") == "premium")

                        if is_active_sub and not preserve_expiry and device_limit is not None:
                            curr_limit = owner.get("subscription_device_limit")
                            compatible = curr_limit is None or curr_limit == device_limit
                            if device_upgrade is not None:
                                source_limit, priced_days = device_upgrade
                                curr_limit = subscription_device_limit(owner, TARIFFS)
                                # The quote priced both extra devices for the remaining term and renewal.
                                compatible = exp is not None and (
                                    curr_limit == device_limit or (
                                        curr_limit == source_limit < device_limit
                                        and exp - now_utc <= timedelta(days=priced_days + 1)
                                    )
                                )
                            if not compatible:
                                logger.warning(
                                    "[SUBSCRIPTION] Rejected incompatible device transition for tg_id=%s: "
                                    "current=%s, requested=%s",
                                    tg_id, curr_limit, device_limit,
                                )
                                await conn.execute(
                                    "UPDATE payments SET entitlement_status=$2, entitlement_issue=$3 WHERE id=$1",
                                    inserted, "needs_review", "incompatible_device_limit",
                                )
                                return False

                # Security B5: Do not mutate premium VPN access for proxy_only / custom_0_*
                if not tariff_code.startswith(("proxy_only", "custom_0_")):
                    updated = await conn.execute(
                        "UPDATE tg_users SET access_type='premium', subscription_tariff_code=$2, "
                        "sub_token=COALESCE(NULLIF(sub_token, ''), $6), "
                        "promo_discount_percent=0, promo_discount_expires_at=NULL, "
                        "subscription_device_limit=CASE WHEN $4 THEN "
                        "GREATEST(COALESCE(subscription_device_limit, 0), COALESCE($3, 0)) "
                        "ELSE COALESCE($3, subscription_device_limit) END, subscription_expires_at="
                        "CASE WHEN $4 THEN subscription_expires_at "
                        "WHEN access_type='premium' AND subscription_expires_at IS NULL THEN NULL "
                        "ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) + ($5::int * INTERVAL '1 month') END "
                        "WHERE tg_id=$1 AND (NOT $4 AND $5::int > 0 OR "
                        "(access_type='premium' AND subscription_expires_at IS NOT NULL AND subscription_expires_at > NOW()))",
                        tg_id, tariff_code, device_limit, preserve_expiry, months, secrets.token_urlsafe(32),
                    )
                    if (preserve_expiry or months <= 0) and not str(updated or "").endswith(" 1"):
                        await conn.execute(
                            "UPDATE payments SET entitlement_status=$2, entitlement_issue=$3 WHERE id=$1",
                            inserted, "needs_review", "subscription_transition_rejected",
                        )
                        return False
                if operation_id:
                    if grant_proxy_months and grant_proxy_quota_gb:
                        await conn.execute(
                            "INSERT INTO proxy_grant_outbox "
                            "(operation_id, tg_id, months, quota_gb) "
                            "VALUES ($1, $2, $3, $4) ON CONFLICT (operation_id) DO NOTHING",
                            operation_id, tg_id, grant_proxy_months, grant_proxy_quota_gb,
                        )
                    if grant_awg_months:
                        await conn.execute(
                            "INSERT INTO awg_grant_outbox "
                            "(operation_id, tg_id, months, quota_gb) "
                            "VALUES ($1, $2, $3, $4) ON CONFLICT (operation_id) DO NOTHING",
                            operation_id, tg_id, grant_awg_months,
                            grant_awg_quota_gb or 30,
                        )
                await conn.execute(
                    "UPDATE payments SET entitlement_status=$2, entitlement_issue=$3 WHERE id=$1",
                    inserted, "recorded", None,
                )
                return True

    @classmethod
    async def has_paid_subscription(cls, tg_id: int) -> bool:
        row = await cls.fetchrow(
            "SELECT 1 FROM payments WHERE tg_id = $1 "
            "UNION ALL "
            "SELECT 1 FROM user_claim_history WHERE tg_id = $1 AND first_paid_at IS NOT NULL "
            "LIMIT 1",
            tg_id,
        )
        return row is not None
