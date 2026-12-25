"""Persistent snapshots for payment callbacks."""

import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from _database.subscriptions import SubscriptionsMixin


@pytest.mark.asyncio
async def test_checkout_quote_is_bound_to_owner_and_provider(monkeypatch):
    purchase = {"base_code": "pro", "tariff": {"rubles": 149, "stars": 198}}
    calls = []

    async def execute(query, *args):
        calls.append((query, args))

    async def fetchrow(query, quote_id, tg_id, provider):
        if (quote_id, tg_id, provider) != ("quote-id-123456789012", 101, "stars"):
            return None
        return {"purchase_code": "pro", "purchase_snapshot": json.dumps(purchase)}

    monkeypatch.setattr(SubscriptionsMixin, "execute", execute, raising=False)
    monkeypatch.setattr(SubscriptionsMixin, "fetchrow", fetchrow, raising=False)
    monkeypatch.setattr(
        "_database.subscriptions.secrets.token_urlsafe",
        lambda _: "quote-id-123456789012",
    )

    quote_id = await SubscriptionsMixin.create_checkout_quote(101, "pro", purchase, "stars")
    quote = await SubscriptionsMixin.get_checkout_quote(quote_id, 101, "stars")

    assert json.loads(calls[0][1][4]) == purchase
    assert quote == {"purchase_code": "pro", "purchase": purchase}
    assert await SubscriptionsMixin.get_checkout_quote(quote_id, 102, "stars") is None
    assert await SubscriptionsMixin.get_checkout_quote(quote_id, 101, "platega") is None


@pytest.mark.asyncio
async def test_new_purchase_uses_catalog_and_legacy_callback_keeps_configured_price(monkeypatch):
    from config import CUSTOM_TARIFFS_BY_DEVICES, TARIFFS
    from database import Database
    from handlers._subscription import pricing

    catalog = {
        "presets": {
            code: {"rubles": tariff["rubles"], "stars": tariff["stars"]}
            for code, tariff in TARIFFS.items()
        },
        "custom": {
            str(devices): {"rubles": tariff["rubles"], "stars": tariff["stars"]}
            for devices, tariff in CUSTOM_TARIFFS_BY_DEVICES.items()
        },
    }
    catalog["presets"]["pro"] = {"rubles": 211, "stars": 281}
    catalog["custom"]["5"] = {"rubles": 211, "stars": 281}
    catalog["custom"]["2"] = {"rubles": 95, "stars": 126}
    catalog["custom"]["6"] = {"rubles": 219, "stars": 291}

    monkeypatch.setattr(Database, "_pool", object(), raising=False)
    monkeypatch.setattr(
        Database, "get_tariff_price_catalog", AsyncMock(return_value=catalog), raising=False,
    )
    monkeypatch.setattr(
        Database, "get_checkout_quote", AsyncMock(return_value=None), raising=False,
    )
    monkeypatch.setattr(
        pricing, "_validate_user_addon_purchase", AsyncMock(return_value=True),
    )
    monkeypatch.setattr(pricing, "active_promo_discount_percent", AsyncMock(return_value=0))

    purchase = await pricing.resolve_user_purchase("pro", 101)
    assert (purchase["tariff"]["rubles"], purchase["tariff"]["stars"]) == (211, 281)
    custom = await pricing.resolve_user_purchase("custom_2_2", 101)
    assert (custom["tariff"]["rubles"], custom["tariff"]["stars"]) == (190, 252)
    assert (await pricing.current_tariffs())["pro"]["rubles"] == 211

    legacy = await pricing.resolve_checkout_reference("pro", 101, "stars")
    assert legacy is not None
    assert (legacy[1]["tariff"]["rubles"], legacy[1]["tariff"]["stars"]) == (179, 238)


@pytest.mark.asyncio
async def test_quote_callback_uses_snapshot_without_loading_current_catalog(monkeypatch):
    from database import Database
    from handlers._subscription import pricing

    snapshot = {"base_code": "pro", "tariff": {"rubles": 149, "stars": 198}}
    monkeypatch.setattr(Database, "get_checkout_quote", AsyncMock(return_value={
        "purchase_code": "pro", "purchase": snapshot,
    }), raising=False)

    async def unexpected_catalog_read():
        raise AssertionError("frozen checkout quote must not read current prices")

    monkeypatch.setattr(
        Database, "get_tariff_price_catalog", unexpected_catalog_read, raising=False,
    )
    assert await pricing.resolve_checkout_reference("q:quote-id-123456789012", 101, "stars") == (
        "pro", snapshot, "quote-id-123456789012",
    )


def test_frozen_quote_display_name_uses_its_device_snapshot():
    from handlers._subscription.pricing import purchase_display_name

    assert purchase_display_name({"tariff": {"name": "deytt./custom", "devices": 5}}) == "deytt./pro"
    assert purchase_display_name({"tariff": {"name": "deytt./ultra", "devices": 10}}) == "deytt./family"
    assert purchase_display_name({
        "tariff": {"name": "deytt./custom", "devices": 5},
        "proxy_addon": {"gb": 10},
    }) == "deytt./pro*"


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["stars", "platega"])
async def test_old_ultra_quote_cannot_grow_from_ten_to_thirty_devices(monkeypatch, provider):
    from database import Database
    from handlers._subscription import pricing

    quote_id = "old-ultra-quote-1234"
    snapshot = {
        "base_code": "ultra",
        "tariff": {
            "name": "deytt./ultra", "devices": 10,
            "months": 1, "rubles": 299, "stars": 396,
        },
    }
    monkeypatch.setattr(Database, "get_checkout_quote", AsyncMock(return_value={
        "purchase_code": "ultra", "purchase": snapshot,
    }))

    resolved = await pricing.resolve_checkout_reference(f"q:{quote_id}", 101, provider)
    assert resolved == ("ultra", snapshot, quote_id)
    assert pricing.purchase_display_name(snapshot) == "deytt./family"

    calls = []

    async def record(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    await pricing._record_purchase(
        record, 101, "old-ultra", "ultra", 396, snapshot["tariff"],
        checkout_quote_id=quote_id,
    )
    assert calls[0][1]["device_limit"] == 10


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["stars", "platega"])
@pytest.mark.parametrize(
    ("code", "devices", "rubles", "stars"),
    [
        ("start", 1, 59, 78), ("plus", 3, 107, 142),
        ("pro", 5, 179, 238), ("ultra", 10, 299, 396),
        ("custom_4_6", 4, 858, 1140),
    ],
)
async def test_legacy_invoice_keeps_its_original_price_and_device_limit(
    monkeypatch, provider, code, devices, rubles, stars,
):
    from datetime import UTC, datetime, timedelta

    from handlers._subscription import pricing

    monkeypatch.setattr(pricing, "active_promo_discount_percent", AsyncMock(return_value=0))
    if code == "ultra":
        monkeypatch.setattr(pricing, "_fetch_user_for_validation", AsyncMock(return_value={
            "access_type": "premium",
            "blocked_at": None,
            "subscription_expires_at": datetime.now(UTC).replace(tzinfo=None) + timedelta(days=20),
            "subscription_tariff_code": "ultra",
            "subscription_device_limit": 10,
        }))
    resolved = await pricing.resolve_checkout_reference(code, 101, provider)

    assert resolved is not None
    tariff = resolved[1]["tariff"]
    assert (tariff["devices"], tariff["rubles"], tariff["stars"]) == (
        devices, rubles, stars,
    )
    if code == "ultra":
        assert tariff.get("device_limit", tariff["devices"]) == 10


@pytest.mark.asyncio
async def test_bot_migration_seeds_shared_tariff_prices_idempotently(monkeypatch):
    from _database.core import CoreMixin
    from config import CUSTOM_TARIFFS_BY_DEVICES, TARIFFS

    calls = []

    async def execute(cls, query, *args):
        calls.append((query, args))

    monkeypatch.setattr(CoreMixin, "execute", classmethod(execute))
    await CoreMixin.ensure_migrated()

    migration = [(query, args) for query, args in calls if "tariff_price_catalog" in query]
    create = next(
        query for query, _ in migration
        if "CREATE TABLE IF NOT EXISTS tariff_price_catalog" in query
    )
    assert "schema_version SMALLINT NOT NULL DEFAULT 2" in create
    assert "previous_prices JSONB" in create and "previous_revision INTEGER" in create
    assert not any("ALTER TABLE tariff_price_catalog" in query for query, _ in migration)
    seed = next(args for query, args in migration if "ON CONFLICT" in query)
    catalog = json.loads(seed[0])
    assert catalog["presets"]["pro"] == {
        "rubles": TARIFFS["pro"]["rubles"], "stars": TARIFFS["pro"]["stars"],
    }
    assert catalog["custom"]["5"] == {
        "rubles": CUSTOM_TARIFFS_BY_DEVICES[5]["rubles"],
        "stars": CUSTOM_TARIFFS_BY_DEVICES[5]["stars"],
    }
    campaign_seed = next(
        query for query, _ in calls
        if "INSERT INTO promo_codes" in query and "EXAMPLE_TRIAL_PROMO" in query
    )
    assert "'trial_discount', 14, 'family'" in campaign_seed


@pytest.mark.asyncio
async def test_bot_catalog_loader_decodes_shared_json_prices(monkeypatch):
    from config import TARIFFS

    calls = []

    async def fetchrow(cls, query, *args):
        calls.append((query, args))
        return {"prices": json.dumps({
            "presets": {code: {"rubles": row["rubles"], "stars": row["stars"]}
                        for code, row in TARIFFS.items()},
            "custom": {},
        })}

    monkeypatch.setattr(SubscriptionsMixin, "_pool", object(), raising=False)
    monkeypatch.setattr(SubscriptionsMixin, "fetchrow", classmethod(fetchrow), raising=False)
    loaded = await SubscriptionsMixin.get_tariff_price_catalog()

    assert loaded["presets"]["pro"]["rubles"] == TARIFFS["pro"]["rubles"]
    assert "tariff_price_catalog" in calls[0][0]


class _Connection:
    def __init__(self):
        self.args = None

    @asynccontextmanager
    async def transaction(self):
        yield

    async def fetchval(self, query, *args):
        self.args = (query, args)
        return 1


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


@pytest.mark.asyncio
async def test_unmatched_confirmed_payment_is_kept_for_review(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(SubscriptionsMixin, "_pool", _Pool(connection), raising=False)

    saved = await SubscriptionsMixin.record_unmatched_paid_payment(
        101, "charge-unmatched", 198, "XTR", "quote_missing", "quote-id-123456789012",
    )

    query, args = connection.args
    assert saved
    assert "needs_review" in query and "checkout_quote_id" in query
    assert args == (
        101, "charge-unmatched", 198, "XTR", "quote-id-123456789012", "quote_missing",
    )
