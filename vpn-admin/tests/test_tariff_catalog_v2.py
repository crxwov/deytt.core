"""Device-based identity must not reinterpret previously purchased entitlements."""

from datetime import datetime

import pytest

from app import tariff_catalog as catalog


@pytest.mark.parametrize(
    "devices,code,monthly",
    [(1, "start", 59), (3, "plus", 109), (5, "pro", 179),
     (10, "family", 299), (20, "max", 499), (30, "ultra", 699),
     (2, "custom", 84), (4, "custom", 144), (7, "custom", 227),
     (15, "custom", 399), (29, "custom", 679)],
)
def test_manual_device_selection_resolves_identity_and_price_at_any_duration(devices, code, monthly):
    assert catalog.tariff_code_for_devices(devices) == code
    assert catalog.tariff_name_for_devices(devices) == f"deytt./{code}"
    from datetime import timedelta, timezone
    msk = timezone(timedelta(hours=3))
    before = datetime(2026, 12, 31, 23, 59, 59, tzinfo=msk)
    after = datetime(2027, 1, 1, 0, 0, 0, tzinfo=msk)
    for months in (1, 3, 6):
        tariff = catalog.calculate_custom_tariff(devices=devices, traffic_gb=None, months=months, now=before)
        assert tariff.total_price_rub == monthly * months
    with pytest.raises(ValueError):
        catalog.calculate_custom_tariff(devices=devices, traffic_gb=None, months=7, now=before)
    assert catalog.calculate_custom_tariff(devices=devices, traffic_gb=None, months=12, now=after).months == 12


@pytest.mark.parametrize("devices", [0, 31, -1, True, 2.5, "5"])
def test_device_identity_rejects_invalid_counts(devices):
    with pytest.raises(ValueError):
        catalog.tariff_code_for_devices(devices)


@pytest.mark.parametrize(
    "user,limit,code",
    [
        ({"subscription_tariff_code": "ultra", "subscription_device_limit": 10}, 10, "family"),
        ({"subscription_tariff_code": "ultra", "subscription_expires_at": datetime(2027, 1, 1)}, 10, "family"),
        ({"subscription_tariff_code": "custom_5_12", "subscription_device_limit": 5}, 5, "pro"),
        ({"subscription_tariff_code": "custom_7_3", "subscription_device_limit": 7}, 7, "custom"),
        ({"subscription_tariff_code": "ultra", "subscription_device_limit": 30}, 30, "ultra"),
        ({"subscription_tariff_code": "max", "subscription_device_limit": 20}, 20, "max"),
        ({"subscription_tariff_code": "pro", "subscription_unlimited_devices": True}, None, "ultra"),
        ({"subscription_tariff_code": "proxy_only", "subscription_device_limit": 0}, 0, "proxy_only"),
        ({"subscription_tariff_code": "custom_0_3", "subscription_device_limit": 0}, 0, "proxy_only"),
        ({"subscription_tariff_code": "proxy_only", "subscription_device_limit": 5}, 5, "pro"),
    ],
)
def test_existing_subscription_identity_uses_actual_entitlement_without_mutation(user, limit, code):
    original = dict(user)
    assert catalog.resolve_subscription_device_limit(user) == limit
    assert catalog.resolve_subscription_tariff_code(user) == code
    name = "deytt./mt" if code == "proxy_only" else f"deytt./{code}"
    assert catalog.resolve_subscription_tariff_name(user) == name
    assert user == original


def test_stars_round_up_per_month_and_anchor_prices_match_custom():
    for code, devices, rubles, stars in [
        ("start", 1, 59, 81), ("plus", 3, 109, 149), ("pro", 5, 179, 244),
        ("family", 10, 299, 407), ("max", 20, 499, 679), ("ultra", 30, 699, 951),
    ]:
        tariff = catalog.get_preset_tariff(code)
        custom = catalog.calculate_custom_tariff(devices=devices, traffic_gb=None, months=1)
        assert (tariff.price_rub, tariff.price_stars) == (rubles, stars)
        assert (custom.total_price_rub, custom.price_stars) == (rubles, stars)
