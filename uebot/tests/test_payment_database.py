"""Atomic database contract for subscription purchases."""

import pytest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from _database.subscriptions import SubscriptionsMixin


class Transaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class Connection:
    def __init__(self, inserted=1, owner=None):
        self.inserted = inserted
        self.owner = owner or {
            "access_type": "free",
            "subscription_expires_at": None,
            "subscription_device_limit": None,
        }
        self.fetchval_calls = []
        self.execute_calls = []
        self.fetchrow_calls = []

    def transaction(self):
        return Transaction()

    async def fetchval(self, *args):
        self.fetchval_calls.append(args)
        return self.inserted

    async def fetchrow(self, *args):
        self.fetchrow_calls.append(args)
        return self.owner

    async def execute(self, *args):
        self.execute_calls.append(args)
        return "UPDATE 1"


class Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *args):
        return False


class Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return Acquire(self.connection)


@pytest.mark.asyncio
async def test_payment_insert_and_entitlement_update_share_one_transaction(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        101, "charge", "pro", 198, 1, device_limit=5,
    )

    assert applied is True
    assert connection.fetchval_calls[0][1:] == (101, "charge", "pro", 198, Decimal("198"), "XTR", None)
    update = connection.execute_calls[0]
    assert "promo_discount_percent=0, promo_discount_expires_at=NULL" in update[0]
    assert "GREATEST(COALESCE(subscription_expires_at, NOW()), NOW())" in update[0]
    assert "$5::int * INTERVAL '1 month'" in update[0]
    assert "sub_token=COALESCE(NULLIF(sub_token, ''), $6)" in update[0]
    assert update[1:6] == (101, "pro", 5, False, 1)
    assert len(update[6]) == 43
    recorded = next(call for call in connection.execute_calls if "entitlement_status" in call[0])
    assert recorded[1:] == (1, "recorded", None)


@pytest.mark.asyncio
async def test_confirmed_provider_amount_and_currency_are_persisted(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin.record_external_paid_subscription(
        101, "tx", "pro", 198, 1, device_limit=5,
        paid_amount=Decimal("201.92"), currency="RUB", checkout_quote_id="quote-id-123456789012",
    )

    assert applied is True
    statement, *params = connection.fetchval_calls[0]
    assert "paid_amount, currency" in statement
    assert "checkout_quote_id" in statement
    assert tuple(params[-3:]) == (Decimal("201.92"), "RUB", "quote-id-123456789012")


@pytest.mark.asyncio
async def test_missing_user_keeps_confirmed_payment_in_review_queue(monkeypatch):
    connection = Connection()
    connection.owner = None
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        999, "charge-orphan", "pro", 198, 1, device_limit=5,
        paid_amount=198, currency="XTR",
    )

    assert applied is False
    assert not any("UPDATE tg_users" in call[0] for call in connection.execute_calls)
    review = next(call for call in connection.execute_calls if "entitlement_status" in call[0])
    assert review[1:] == (1, "needs_review", "user_missing")


@pytest.mark.asyncio
async def test_duplicate_charge_is_idempotent_and_does_not_extend_again(monkeypatch):
    connection = Connection(inserted=None)
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        101, "charge", "pro", 198, 1, device_limit=5,
    )

    assert applied is False
    assert connection.execute_calls == []


@pytest.mark.asyncio
async def test_device_addon_keeps_expiry_and_never_reduces_limit(monkeypatch):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    connection = Connection(owner={
        "access_type": "premium", "subscription_expires_at": future,
        "subscription_device_limit": 5,
    })
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    await SubscriptionsMixin._record_paid_subscription(
        101, "device-charge", "custom_5_1", 20, 0,
        device_limit=5, preserve_expiry=True,
    )

    update = connection.execute_calls[0]
    assert "GREATEST(COALESCE(subscription_device_limit, 0), COALESCE($3, 0))" in update[0]
    assert "CASE WHEN $4 THEN subscription_expires_at" in update[0]
    assert update[1:6] == (101, "custom_5_1", 5, True, 0)


@pytest.mark.asyncio
async def test_payment_and_grant_outbox_share_one_transaction(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        101,
        "charge-with-grants",
        "pro",
        198,
        1,
        device_limit=5,
        operation_id="stars:charge-with-grants",
        grant_awg_months=1,
        grant_proxy_months=1,
        grant_proxy_quota_gb=100,
    )

    assert applied is True
    statements = [call[0] for call in connection.execute_calls]
    assert any("proxy_grant_outbox" in statement for statement in statements)
    assert any("awg_grant_outbox" in statement for statement in statements)


@pytest.mark.asyncio
async def test_external_reversal_marks_payment_and_revokes_current_entitlement(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    revoked_tg_id = await SubscriptionsMixin.revoke_external_paid_subscription("tx")

    assert revoked_tg_id == 1
    statement, charge_id = connection.fetchval_calls[0]
    assert "SET reversed_at=COALESCE(p.reversed_at, NOW())" in statement
    assert "EXISTS (SELECT 1 FROM revoked)" in statement
    assert "SET state='canceled'" in statement
    assert "reversal_cleanup_pending=EXISTS (SELECT 1 FROM cleanup)" in statement
    assert "newer.reversed_at IS NULL" in statement
    assert charge_id == "platega:tx"


@pytest.mark.asyncio
async def test_proxy_only_purchase_records_payment_and_outbox_without_touching_tg_users(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        101,
        "charge-proxy-only",
        "proxy_only",
        360,
        3,
        device_limit=0,
        operation_id="stars:charge-proxy-only",
        grant_proxy_months=3,
        grant_proxy_quota_gb=50,
    )

    assert applied is True
    statements = [call[0] for call in connection.execute_calls]
    assert not any("UPDATE tg_users" in statement for statement in statements)
    assert any("proxy_grant_outbox" in statement for statement in statements)



@pytest.mark.asyncio
async def test_incompatible_device_limit_transition_is_rejected_on_active_subscription(monkeypatch):
    from datetime import datetime, timedelta, timezone
    future = datetime.now(timezone.utc) + timedelta(days=365)
    owner = {
        "access_type": "premium",
        "subscription_expires_at": future,
        "subscription_device_limit": 1,
    }
    connection = Connection(inserted=1, owner=owner)
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        101, "charge-incompatible", "ultra", 500, 1, device_limit=10, preserve_expiry=False,
    )
    assert applied is False
    assert not any("UPDATE tg_users" in call[0] for call in connection.execute_calls)
    review = next(call for call in connection.execute_calls if "entitlement_status" in call[0])
    assert review[1:] == (1, "needs_review", "incompatible_device_limit")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("current_limit", "remaining_days", "applies"),
    [(1, 5, True), (2, 5, True), (3, 5, False), (1, 35, False)],
)
async def test_paid_upgrade_checks_current_state_under_lock(
    monkeypatch, current_limit, remaining_days, applies,
):
    from handlers._subscription import pricing

    connection = Connection(owner={
        "access_type": "premium",
        "subscription_expires_at": datetime.now(timezone.utc) + timedelta(days=remaining_days),
        "subscription_device_limit": current_limit,
    })
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)
    code = "custom_upgrade_1_2_5_3"
    tariff = pricing._tariff(code)

    applied = await pricing._record_purchase(
        SubscriptionsMixin.record_external_paid_subscription,
        101, "paid-upgrade", code, tariff["rubles"], tariff, paid_amount=Decimal("290.52"),
    )

    assert applied is applies
    assert "FOR UPDATE" in connection.fetchrow_calls[0][0]
    if applies:
        update = next(call for call in connection.execute_calls if "UPDATE tg_users" in call[0])
        assert update[1:6] == (101, "custom_2_1", 2, False, 3)
        assert connection.execute_calls[-1][1:] == (1, "recorded", None)
    else:
        assert not any("UPDATE tg_users" in call[0] for call in connection.execute_calls)
        assert connection.execute_calls[-1][1:] == (1, "needs_review", "incompatible_device_limit")


@pytest.mark.asyncio
async def test_compatible_device_limit_transition_is_accepted_on_active_subscription(monkeypatch):
    from datetime import datetime, timedelta, timezone
    future = datetime.now(timezone.utc) + timedelta(days=365)
    owner = {
        "access_type": "premium",
        "subscription_expires_at": future,
        "subscription_device_limit": 1,
    }
    connection = Connection(inserted=1, owner=owner)
    monkeypatch.setattr(SubscriptionsMixin, "_pool", Pool(connection), raising=False)

    applied = await SubscriptionsMixin._record_paid_subscription(
        101, "charge-compatible", "standard", 198, 1, device_limit=1, preserve_expiry=False,
    )
    assert applied is True
    assert len(connection.execute_calls) == 2
    assert "entitlement_status" in connection.execute_calls[1][0]


@pytest.mark.asyncio
async def test_pricing_rejects_incompatible_base_plan_for_active_user():
    from handlers._subscription import pricing
    from datetime import datetime, timedelta
    future = datetime.utcnow() + timedelta(days=365)
    user = {
        "access_type": "premium",
        "subscription_expires_at": future,
        "subscription_device_limit": 1,
        "subscription_tariff_code": "custom_1_36",
    }
    ultra_tariff = {"devices": 10, "months": 1, "rubles": 500, "stars": 250}
    valid = await pricing._validate_user_addon_purchase("ultra", ultra_tariff, 101, user=user)
    assert valid is False

    standard_tariff = {"devices": 1, "months": 1, "rubles": 198, "stars": 100}
    valid2 = await pricing._validate_user_addon_purchase("custom_1_1", standard_tariff, 101, user=user)
    assert valid2 is True
