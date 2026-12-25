"""Promo entitlements stay aligned with the named tariff snapshots."""

from datetime import datetime

import pytest

from _database.promos import PromosMixin
from config import TARIFFS


class _Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _Connection:
    def __init__(self, promo):
        self.promo = promo
        self.fetchval_calls = []

    def transaction(self):
        return _Transaction()

    async def fetchrow(self, query, *args):
        if "FROM tg_users" in query:
            return {"tg_id": 42}
        if "FROM promo_codes" in query:
            return self.promo
        return None

    async def fetchval(self, query, *args):
        self.fetchval_calls.append((query, args))
        if "UPDATE tg_users" in query:
            return args[0]
        return 1

    async def execute(self, query, *args):
        return "UPDATE 1"


class _Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *args):
        return False


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _Acquire(self.connection)


@pytest.mark.asyncio
@pytest.mark.parametrize("tariff_code", ["family", "ultra"])
async def test_trial_discount_grants_the_configured_tier_for_fourteen_days(
    monkeypatch, tariff_code,
):
    expires_at = datetime(2026, 12, 10)
    connection = _Connection({
        "id": 9,
        "reward_type": "trial_discount",
        "reward_value": 14,
        "reward_tariff_code": tariff_code,
        "discount_percent": 20,
        "expires_at": expires_at,
        "max_uses": None,
        "used_count": 0,
        "is_active": True,
    })
    monkeypatch.setattr(PromosMixin, "_pool", _Pool(connection), raising=False)

    result = await PromosMixin.redeem_promo_code(42, "TEST")

    assert result == (True, "promo_applied_trial_discount", 0)
    update_query, update_args = next(
        (query, args) for query, args in connection.fetchval_calls
        if "UPDATE tg_users" in query
    )
    assert (update_args[1], update_args[2], update_args[3], update_args[4], update_args[5]) == (
        tariff_code, TARIFFS[tariff_code]["devices"], 14, 20, expires_at,
    )
    assert "THEN NULL ELSE GREATEST(COALESCE(subscription_expires_at, NOW()), NOW())" in update_query
    assert "+ ($4::int * INTERVAL '1 day')" in update_query


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "promo_code,redeem_result,expect_notification",
    [
        ("  SAMPLEPROMO2026 ", (True, "promo_applied_days", 1), True),
        ("SAMPLEPROMO2026", (False, "promo_already_used", 0), False),
        ("OTHER", (True, "promo_applied_days", 1), False),
    ],
)
async def test_samplepromo2026_sends_notification_only_on_success(
    monkeypatch, promo_code, redeem_result, expect_notification,
):
    from types import SimpleNamespace
    from handlers._subscription import promo as promo_handler

    sent = []

    async def noop(*_args, **_kwargs):
        return None

    async def fake_lang(_tg_id):
        return "ru"

    async def fake_redeem(_tg_id, _code):
        return redeem_result

    async def fake_send_message(_bot, chat_id, text, **_kwargs):
        sent.append((chat_id, text))
        return True

    monkeypatch.setattr(promo_handler.helpers, "_ensure_promo_user", noop)
    monkeypatch.setattr(promo_handler.helpers, "_language", fake_lang)
    monkeypatch.setattr(promo_handler.Database, "redeem_promo_code", fake_redeem)
    monkeypatch.setattr(promo_handler.MessageManager, "send_or_edit", noop)
    monkeypatch.setattr(promo_handler.grants, "issue_promo_plans", noop)
    monkeypatch.setattr(promo_handler.helpers, "send_payment_message", fake_send_message)

    class FakeState:
        async def clear(self):
            pass

    message = SimpleNamespace(
        text=promo_code,
        bot=object(),
        chat=SimpleNamespace(id=12345),
        from_user=SimpleNamespace(id=12345),
        delete=noop,
    )

    await promo_handler.redeem_promo(message, FakeState())

    expected_text = "promo activated"
    if expect_notification:
        assert sent == [(12345, expected_text)]
    else:
        assert sent == []
