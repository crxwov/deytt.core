"""Transactional cleanup of all records belonging to a Telegram user."""

REQUIRED_USER_DELETE_QUERIES = (
    "DELETE FROM happ_devices WHERE tg_id=?",
    "DELETE FROM payments WHERE tg_id=?",
    "DELETE FROM clients WHERE tg_id=?",
    "DELETE FROM tickets WHERE tg_id=?",
    "DELETE FROM user_actions WHERE tg_id=?",
)
OPTIONAL_USER_DELETE_QUERIES = {
    "feedback": "DELETE FROM feedback WHERE tg_id::bigint=?",
    "user_logs": "DELETE FROM user_logs WHERE tg_id::bigint=?",
    "tg_app_sessions": "DELETE FROM tg_app_sessions WHERE tg_id=?",
    "deytt_app_devices": "DELETE FROM deytt_app_devices WHERE tg_id=?",
}


async def _delete_user_records(d, tg_id: int) -> None:
    """Удаляет все связанные с пользователем записи, сохраняя защиту от повтора промо/триала/рефералов."""
    await d.execute(
        """
        INSERT INTO user_claim_history (tg_id, trial_claimed_at, referral_rewarded_at)
        SELECT u.tg_id, u.trial_used_at, r.rewarded_at
        FROM tg_users u
        LEFT JOIN referrals r ON r.invitee_tg_id = u.tg_id
        WHERE u.tg_id = ?
          AND (u.trial_used_at IS NOT NULL OR r.rewarded_at IS NOT NULL)
        ON CONFLICT (tg_id) DO UPDATE SET
            trial_claimed_at = COALESCE(user_claim_history.trial_claimed_at, EXCLUDED.trial_claimed_at),
            referral_rewarded_at = COALESCE(user_claim_history.referral_rewarded_at, EXCLUDED.referral_rewarded_at)
        """,
        (tg_id,),
    )
    for query in REQUIRED_USER_DELETE_QUERIES:
        await d.execute(query, (tg_id,))
    optional_rows = await (
        await d.execute(
            """SELECT DISTINCT table_name FROM information_schema.columns
           WHERE table_schema='public' AND column_name='tg_id'
             AND table_name IN ('feedback', 'user_logs', 'tg_app_sessions', 'deytt_app_devices')"""
        )
    ).fetchall()
    for (table,) in optional_rows:
        await d.execute(OPTIONAL_USER_DELETE_QUERIES[table], (tg_id,))
    await d.execute("DELETE FROM tg_users WHERE tg_id=?", (tg_id,))

