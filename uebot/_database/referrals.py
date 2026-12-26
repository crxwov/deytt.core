"""Transactional referral rewards."""

from database_shared import *  # noqa: F401,F403


class ReferralsMixin:
    @classmethod
    async def reward_referral_on_join(cls, invitee_tg_id: int, days: int = 3) -> Optional[int]:
        """Reward inviter and invitee once after the referral is captured."""
        if days <= 0:
            raise ValueError("Referral reward days must be positive")
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                referral = await conn.fetchrow(
                    "SELECT inviter_tg_id FROM referrals "
                    "WHERE invitee_tg_id=$1 AND rewarded_at IS NULL FOR UPDATE",
                    invitee_tg_id,
                )
                if not referral:
                    return None
                claim = await conn.fetchrow(
                    "INSERT INTO user_claim_history (tg_id, referral_rewarded_at) "
                    "VALUES ($1, NOW()) "
                    "ON CONFLICT (tg_id) DO UPDATE "
                    "SET referral_rewarded_at = NOW() "
                    "WHERE user_claim_history.referral_rewarded_at IS NULL "
                    "RETURNING tg_id",
                    invitee_tg_id,
                )
                if not claim:
                    return None
                inviter_tg_id = referral["inviter_tg_id"]
                await conn.execute(
                    "UPDATE tg_users SET "
                    "access_type=CASE WHEN access_type='premium' AND subscription_expires_at IS NULL "
                    "THEN access_type ELSE 'premium' END, "
                    "subscription_expires_at=CASE WHEN access_type='premium' AND subscription_expires_at IS NULL "
                    "THEN NULL ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW()) "
                    "+ make_interval(days => $3) END WHERE tg_id IN ($1, $2)",
                    inviter_tg_id, invitee_tg_id, days,
                )
                await conn.execute(
                    "UPDATE referrals SET rewarded_at=NOW(), reward_days=$2 WHERE invitee_tg_id=$1",
                    invitee_tg_id, days,
                )
                return inviter_tg_id

    @classmethod
    async def reward_referral_on_payment(
        cls, invitee_tg_id: int, discount_percent: int = 10
    ) -> Optional[int]:
        """Начисляет пригласившему скидку (по умолчанию 10%) один раз при первой оплате друга."""
        if discount_percent <= 0:
            return None
        async with cls._pool.acquire() as conn:
            async with conn.transaction():
                referral = await conn.fetchrow(
                    "SELECT inviter_tg_id, payment_rewarded_at FROM referrals "
                    "WHERE invitee_tg_id=$1 FOR UPDATE",
                    invitee_tg_id,
                )
                if not referral or referral.get("payment_rewarded_at") is not None:
                    return None
                inviter_tg_id = referral["inviter_tg_id"]
                if not inviter_tg_id or inviter_tg_id == invitee_tg_id:
                    return None
                await conn.execute(
                    """
                    UPDATE tg_users
                    SET promo_discount_percent = GREATEST(COALESCE(promo_discount_percent, 0), $2),
                        promo_discount_expires_at = GREATEST(
                            COALESCE(promo_discount_expires_at, NOW()),
                            NOW() + INTERVAL '30 days'
                        )
                    WHERE tg_id = $1
                    """,
                    inviter_tg_id,
                    discount_percent,
                )
                await conn.execute(
                    "UPDATE referrals SET payment_rewarded_at = NOW() WHERE invitee_tg_id = $1",
                    invitee_tg_id,
                )
                return int(inviter_tg_id)


