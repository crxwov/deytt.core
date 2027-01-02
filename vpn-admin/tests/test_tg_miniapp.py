"""Логика кабинета Mini App: состояние подписки и checkout-коды."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI

from app.routers.tg import (
    _iso,
    _profile_payload,
    _resolve_checkout_code,
    _subscription_device_limit,
    CheckoutBody,
    register,
)
from app.routers.tg.models import SettingsBody


def test_iso_accepts_datetime_text_and_none():
    # TEXT-колонки (happ_devices.last_seen) приходят строкой, TIMESTAMP — datetime
    assert _iso(None) is None
    naive = datetime(2026, 9, 12, 10, 30, 0)
    assert _iso(naive) == "2026-09-12T10:30:00Z"
    assert _iso("2026-09-12T10:30:00Z") == "2026-09-12T10:30:00Z"
    assert _iso("2026-09-12 10:30:00") == "2026-09-12T10:30:00Z"
    assert _iso("не дата") == "не дата"


def _user(**overrides) -> dict:
    base = {
        "tg_id": 123, "username": "u", "first_name": "U", "lang": "ru",
        "access_type": "none", "sub_token": "tok", "blocked_at": None,
        "subscription_expires_at": None, "subscription_tariff_code": None,
        "subscription_device_limit": None, "subscription_traffic_limit_bytes": None,
        "subscription_traffic_used_bytes": 0, "subscription_started_at": None,
        "last_activity": None, "onboarding_completed_at": None,
    }
    base.update(overrides)
    return base


def _utc_future(days: int) -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=days)


@pytest.mark.asyncio
async def test_preset_purchase_allowed_only_when_not_paid_active():
    user = _user()
    code, tariff, error = await _resolve_checkout_code(
        1, user, CheckoutBody(kind="preset", plan="plus")
    )
    assert error is None and code == "plus" and tariff["stars"] > 0

    active = _user(access_type="premium", subscription_expires_at=_utc_future(10),
                   subscription_tariff_code="plus")
    _, _, error = await _resolve_checkout_code(
        1, active, CheckoutBody(kind="preset", plan="plus")
    )
    assert error is not None and error.status_code == 409


@pytest.mark.asyncio
async def test_miniapp_quote_uses_persisted_catalog_prices():
    from app import miniapp_pricing
    from app.tariff_prices import default_catalog

    catalog = default_catalog()
    catalog["presets"]["pro"] = {"rubles": 211, "stars": 281}
    catalog["custom"]["5"] = {"rubles": 211, "stars": 281}
    catalog["custom"]["2"] = {"rubles": 89, "stars": 119}
    code, tariff, error = await _resolve_checkout_code(
        1, _user(), CheckoutBody(kind="preset", plan="pro"), price_catalog=catalog,
    )
    custom_code, custom, custom_error = await _resolve_checkout_code(
        1, _user(), CheckoutBody(kind="custom", devices=2, months=2),
        price_catalog=catalog,
    )

    assert error is None and code == "pro"
    assert (tariff["rubles"], tariff["stars"]) == (211, 281)
    assert custom_error is None and custom_code == "custom_2_2"
    assert (custom["rubles"], custom["stars"]) == (208, 281)
    assert (miniapp_pricing.resolve_purchase(code, catalog)["tariff"]["rubles"],
            miniapp_pricing.resolve_purchase(code, catalog)["tariff"]["stars"]) == (211, 281)


def test_public_tariff_catalog_uses_same_persisted_price_source():
    from app import miniapp_pricing
    from app.tariff_prices import default_catalog

    catalog = default_catalog()
    catalog["presets"]["plus"] = {"rubles": 131, "stars": 174}
    catalog["custom"]["3"] = {"rubles": 131, "stars": 174}
    displayed = miniapp_pricing.tariff_catalog_public(catalog)

    assert next(plan for plan in displayed if plan["code"] == "plus")["rubles"] == 131


@pytest.mark.asyncio
async def test_custom_purchase_code_matches_bot_format():
    user = _user()
    code, tariff, error = await _resolve_checkout_code(
        1, user, CheckoutBody(kind="custom", devices=3, months=6)
    )
    assert error is None
    assert code == "custom_3_6"
    assert tariff["stars"] == 149 + 203 * 5

    # Витрина и ботовский pre_checkout считают цену по одному зеркалу.
    from app import miniapp_pricing
    assert tariff == miniapp_pricing.resolve_purchase(code)["tariff"]


@pytest.mark.parametrize(
    "devices,name",
    [(1, "deytt./start"), (2, "deytt./custom"), (3, "deytt./plus"),
     (5, "deytt./pro"), (10, "deytt./family"), (15, "deytt./custom"),
     (20, "deytt./max"), (30, "deytt./ultra")],
)
def test_custom_tariff_names_follow_device_count_at_every_duration(devices, name):
    from app import miniapp_pricing

    tariff = miniapp_pricing.custom_tariff(f"custom_{devices}_6")
    assert tariff["name"] == name


def test_checkout_device_range_ends_at_thirty():
    from pydantic import ValidationError

    assert CheckoutBody(kind="custom", devices=30, months=1).devices == 30
    assert CheckoutBody(kind="upgrade", extra=29, months=1).extra == 29
    with pytest.raises(ValidationError):
        CheckoutBody(kind="custom", devices=31, months=1)


@pytest.mark.asyncio
async def test_add_time_and_add_devices_use_live_device_limit():
    user = _user(
        access_type="premium",
        subscription_expires_at=_utc_future(40),
        subscription_tariff_code="plus",
        subscription_device_limit=3,
    )
    code, tariff, error = await _resolve_checkout_code(
        1, user, CheckoutBody(kind="add_time", months=2)
    )
    assert error is None and code == "custom_add_time_3_2"
    assert tariff["kind"] == "time" and tariff["device_limit"] == 3

    code, tariff, error = await _resolve_checkout_code(
        1, user, CheckoutBody(kind="add_devices", extra=2)
    )
    assert error is None
    current, target, days = code.split("_")[3:]
    assert (current, target) == ("3", "5")
    assert 39 <= int(days) <= 41  # остаток срока в днях (ceil)
    assert tariff["kind"] == "devices" and tariff["preserve_expiry"] is True


@pytest.mark.asyncio
async def test_add_devices_beyond_limit_rejected():
    user = _user(
        access_type="premium", subscription_expires_at=_utc_future(40),
        subscription_tariff_code="ultra", subscription_device_limit=30,
    )
    _, _, error = await _resolve_checkout_code(
        1, user, CheckoutBody(kind="add_devices", extra=1)
    )
    assert error is not None


def test_device_limit_mirror_for_preset_code():
    assert _subscription_device_limit(
        _user(subscription_tariff_code="plus", subscription_expires_at=_utc_future(3))
    ) == 3
    # Legacy «custom_{dl}_1» без явного лимита.
    assert _subscription_device_limit(
        _user(subscription_tariff_code="custom_7_1", subscription_expires_at=_utc_future(3))
    ) == 7


@pytest.mark.asyncio
async def test_legacy_ultra_is_ten_devices_and_displays_family_without_unlimited_flag():
    from app.routers.tg.profile import _latest_tariff_name

    user = _user(
        subscription_tariff_code="ultra", subscription_device_limit=10,
        subscription_expires_at=_utc_future(3), subscription_unlimited_devices=False,
    )
    profile = _profile_payload(user)["subscription"]
    assert _subscription_device_limit(user) == 10
    assert profile["tariff_code"] == "family"
    assert profile["unlimited_devices"] is False
    assert await _latest_tariff_name(user) == "deytt./family"


def test_profile_payload_flags():
    user = _user(access_type="premium", subscription_expires_at=None)
    profile = _profile_payload(user)
    assert profile["subscription"]["unlimited_time"] is True
    assert profile["subscription"]["active"] is True
    blocked = _user(access_type="premium", subscription_expires_at=None,
                    blocked_at=datetime.now(timezone.utc).replace(tzinfo=None))
    assert _profile_payload(blocked)["subscription"]["active"] is False
    assert _profile_payload(blocked)["blocked"] is True


def test_unlimited_devices_flag_wins_over_tariff_and_column():
    """Персональный флаг важнее и колонки лимита, и тарифа (регресс «5/2»)."""
    user = _user(
        access_type="premium", subscription_tariff_code="custom_2_1",
        subscription_device_limit=2, subscription_unlimited_devices=True,
        subscription_expires_at=_utc_future(3),
    )
    assert _subscription_device_limit(user) is None
    assert _profile_payload(user)["subscription"]["unlimited_devices"] is True


def test_settings_body_supports_partial_language_and_theme_updates():
    assert SettingsBody(lang="en").theme is None
    assert SettingsBody(theme="theme1").lang is None


def test_tg_router_exposes_authenticated_traffic_route():
    app = FastAPI()
    register(app)
    paths = app.openapi()["paths"]
    assert "/api/tg/traffic" in paths
    assert "/api/tg/web-auth" in paths
    assert "/api/tg/widget-auth" in paths
    assert "/api/tg/checkout" in paths


def test_tg_traffic_reflects_lte_quota_for_active_subscription(monkeypatch):
    from app.routers.tg import traffic
    from starlette.testclient import TestClient

    user = _user(subscription_tariff_code="ultra", subscription_expires_at=_utc_future(20))

    async def mock_require_tg_id(r):
        return 123, None

    async def mock_fetch_user(tg_id):
        return user

    async def mock_plan_status(db, tg_id):
        return {"quota_bytes": 10_000_000_000, "used_bytes": 100}

    async def mock_awg_status(db, tg_id):
        return None

    async def mock_lte_usage(tg_id):
        return 5_000_000_000

    monkeypatch.setattr(traffic, "_require_tg_id", mock_require_tg_id)
    monkeypatch.setattr(traffic, "_fetch_user", mock_fetch_user)
    monkeypatch.setattr(traffic.mtproxy, "plan_status", mock_plan_status)
    monkeypatch.setattr(traffic.awg_quota, "awg_plan_status", mock_awg_status)
    monkeypatch.setattr(traffic, "lte_monthly_usage", mock_lte_usage)

    app = FastAPI()
    traffic.register(app)
    client = TestClient(app)
    res = client.get("/api/tg/traffic")
    assert res.status_code == 200
    data = res.json()
    assert data["proxy"]["quota_bytes"] == 30_000_000_000
    assert data["proxy"]["used_bytes"] == 5_000_000_000


def test_tg_traffic_lte_fallback_uses_default_max_conns(monkeypatch):
    from app.routers.tg import traffic
    from starlette.testclient import TestClient

    user = _user(subscription_tariff_code="ultra", subscription_expires_at=_utc_future(20))

    async def mock_require_tg_id(r):
        return 123, None

    async def mock_fetch_user(tg_id):
        return user

    async def mock_plan_status(db, tg_id):
        return None

    async def mock_awg_status(db, tg_id):
        return None

    async def mock_lte_usage(tg_id):
        return 0

    monkeypatch.setattr(traffic, "_require_tg_id", mock_require_tg_id)
    monkeypatch.setattr(traffic, "_fetch_user", mock_fetch_user)
    monkeypatch.setattr(traffic.mtproxy, "plan_status", mock_plan_status)
    monkeypatch.setattr(traffic.awg_quota, "awg_plan_status", mock_awg_status)
    monkeypatch.setattr(traffic, "lte_monthly_usage", mock_lte_usage)

    app = FastAPI()
    traffic.register(app)
    res = TestClient(app).get("/api/tg/traffic")
    assert res.status_code == 200
    assert res.json()["proxy"]["per_key_conns"] == 32

