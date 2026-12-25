from datetime import datetime, timedelta, timezone

import pytest

from app.routers.tg.catalog import _resolve_checkout_code
from app.routers.tg.models import CheckoutBody
from app.routers.tg.profile import _profile_payload
from app.tariff_catalog import resolve_effective_device_limit


@pytest.mark.asyncio
async def test_six_bonus_slots_leave_renewal_quote_unchanged():
    user = {
        "tg_id": 42,
        "access_type": "premium",
        "subscription_expires_at": datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=10),
        "subscription_tariff_code": "custom_16_1",
        "subscription_device_limit": 16,
    }
    body = CheckoutBody(kind="add_time", months=1)
    original_quote = await _resolve_checkout_code(42, user, body)

    user["subscription_bonus_devices"] = 6

    assert _profile_payload(user)["subscription"]["effective_device_limit"] == 22
    assert _profile_payload(user)["subscription"]["device_limit"] == 16
    assert await _resolve_checkout_code(42, user, body) == original_quote
    assert original_quote[0] == "custom_add_time_16_1"
    assert original_quote[2] is None


@pytest.mark.parametrize(("paid", "unlimited", "expected"), [(0, False, 0), (16, True, None)])
def test_bonus_does_not_change_proxy_only_or_unlimited_plans(paid, unlimited, expected):
    assert resolve_effective_device_limit({
        "subscription_device_limit": paid,
        "subscription_unlimited_devices": unlimited,
        "subscription_bonus_devices": 6,
    }) == expected
