"""Customer purchase coverage without payment, provisioning or database calls."""

from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app import miniapp_pricing
from app.routers.tg import catalog
from app.routers.tg import common
from app.routers.tg.models import CheckoutBody
from app.routers.tg import proxy
from app.mtproxy import plans
from app.tariff_catalog import AWG_BASE_GB, awg_addon_quote, proxy_addon_quote


NOW = datetime(2026, 10, 14, 12, 0)
REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def bot_pricing(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "dummy")
    monkeypatch.setenv("ADMIN_TG_ID", "0")
    monkeypatch.syspath_prepend(str(REPO_ROOT / "uebot"))
    path = REPO_ROOT / "uebot" / "handlers" / "_subscription" / "pricing.py"
    spec = importlib.util.spec_from_file_location("bot_coverage_pricing", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("code", [
    "start", "plus-awg10x1", "pro-px200x1", "family", "max",
    "ultra-awg200x1-px200x1",
    "custom_1_1-awg10x1-px10x1", "custom_3_6-awg70x6-px20x6",
    "custom_10_6-awg200x6-px200x6", "custom_15_6", "custom_20_6",
    "custom_30_6", "custom_0_1-px10x1",
    "custom_0_6-px200x6", "proxy_only-px50x3",
    "custom_add_devices_1_2_1", "custom_add_devices_2_5_45",
    "custom_add_devices_10_30_45", "custom_add_time_4_6", "custom_add_time_30_6",
    "custom_upgrade_3_5_45_2", "custom_upgrade_3_3_45_2",
    "custom_upgrade_3_5_45_0", "custom_upgrade_9_10_1095_6",
    "custom_upgrade_10_30_45_1", "custom_upgrade_20_30_45_6",
])
def test_purchases_match_authoritative_bot(code, bot_pricing):
    actual = miniapp_pricing.resolve_purchase(code)
    expected = bot_pricing.resolve_purchase(code)
    assert actual == expected
    assert miniapp_pricing.purchase_display_name(actual) == bot_pricing.purchase_display_name(expected)


@pytest.mark.parametrize("code", [
    "custom_0_1", "custom_0_1-awg10x1-px10x1", "custom_0_2-px10x1",
    "custom_31_1-awg10x1", "custom_1_0", "custom_1_7", "start-px15x1", "start-awg210x1",
    "start-awg10x0", "start-px10x7", "start-px10x37", "start-px10x1-awg10x1",
    "custom_add_time_3_1-px10x1", "custom_add_devices_3_4_30-awg10x1",
    "custom_upgrade_3_5_30_2-px10x1", "custom_upgrade_3_3_30_0",
    "custom_upgrade_3_2_30_2", "custom_upgrade_3_5_0_2",
])
def test_invalid_purchase_combinations_fail_closed(code, bot_pricing):
    assert bot_pricing.resolve_purchase(code) is None
    assert miniapp_pricing.resolve_purchase(code) is None


def test_custom_code_generator_matches_bot_and_does_not_mutate_catalog(bot_pricing):
    before = {code: dict(tariff) for code, tariff in miniapp_pricing.TARIFFS.items()}
    for devices, months, proxy_gb, awg_extra_gb in (
        (0, 3, 50, 0), (1, 1, 0, 0), (3, 6, 50, 20), (10, 6, 200, 200),
        (20, 6, 0, 0), (30, 6, 200, 200),
        (0, 1, 0, 0), (1, 1, 15, 0), (1, 1, 0, 210), (11, 1, 10, 0),
    ):
        actual = miniapp_pricing.custom_purchase_code(devices, months, proxy_gb, awg_extra_gb)
        assert actual == bot_pricing.custom_purchase_code(devices, months, proxy_gb, awg_extra_gb)
        if actual:
            miniapp_pricing.resolve_purchase(actual)
    miniapp_pricing.resolve_purchase("pro-awg20x1-px50x1")
    assert miniapp_pricing.TARIFFS == before


@pytest.mark.parametrize("field", ["proxy_gb", "awg_extra_gb"])
@pytest.mark.parametrize("value", [-10, 1, 15, 210])
def test_checkout_validates_addon_range_and_step(field, value):
    with pytest.raises(ValidationError):
        CheckoutBody(kind="custom", devices=1, months=1, **{field: value})


@pytest.fixture
def purchase_routes(monkeypatch):
    user = {
        "tg_id": 123, "lang": "ru", "blocked_at": None, "access_type": "none",
        "subscription_expires_at": None, "subscription_device_limit": None,
        "subscription_tariff_code": None,
    }
    invoices = []
    stored_quotes = []

    async def require_owner(request):
        return user["tg_id"], None

    async def fetch_owner(tg_id):
        assert tg_id == user["tg_id"]
        return user

    async def channel_ok(tg_id):
        assert tg_id == user["tg_id"]
        return True

    async def invoice(code, tariff, lang, quote_id=None):
        invoices.append((code, dict(tariff), lang, quote_id))
        return "https://t.me/test_invoice"

    async def store_quote(query, args=None):
        stored_quotes.append((query, args))

    monkeypatch.setattr(catalog, "_require_tg_id", require_owner)
    monkeypatch.setattr(catalog, "_fetch_user", fetch_owner)
    monkeypatch.setattr(catalog, "_channel_gate_ok", channel_ok)
    monkeypatch.setattr(catalog, "_create_stars_invoice", invoice)
    monkeypatch.setattr(catalog.db, "execute", store_quote)
    monkeypatch.setattr(
        catalog, "secrets", SimpleNamespace(token_urlsafe=lambda _: "miniapp-quote-123456789012"),
        raising=False,
    )
    monkeypatch.setattr(catalog, "check_rate_limit", lambda *args, **kwargs: True)
    monkeypatch.setattr(catalog, "_utcnow", lambda: NOW)
    monkeypatch.setattr(common, "_utcnow", lambda: NOW)
    monkeypatch.setattr(catalog.settings, "bot_token", "dummy")
    app = FastAPI()
    catalog.register(app)
    with TestClient(app) as client:
        yield client, user, invoices, stored_quotes


@pytest.mark.parametrize("params,code", [
    ({"kind": "preset", "plan": "pro", "proxy_gb": 20, "awg_extra_gb": 50}, "pro-awg50x1-px20x1"),
    ({"kind": "custom", "devices": 3, "months": 6, "proxy_gb": 50, "awg_extra_gb": 20}, "custom_3_6-awg20x6-px50x6"),
    ({"kind": "proxy", "months": 3, "proxy_gb": 50}, "custom_0_3-px50x3"),
])
def test_quote_and_checkout_use_same_discounted_bot_purchase(purchase_routes, params, code):
    client, user, invoices, stored_quotes = purchase_routes
    user.update(promo_discount_percent=15, promo_discount_expires_at=NOW + timedelta(days=1))
    quote = client.get("/api/tg/quote", params=params)
    assert quote.status_code == 200
    data = quote.json()
    purchase = miniapp_pricing.resolve_purchase(code)
    expected = miniapp_pricing.apply_discount(purchase["tariff"], 15)
    assert data["code"] == code
    assert data["stars"] == expected["stars"]
    assert data["rubles"] == expected["rubles"]
    assert data["name"] == miniapp_pricing.purchase_display_name(purchase)
    assert data["proxy_addon"] == purchase["proxy_addon"]
    assert data["awg_addon"] == purchase["awg_addon"]
    assert data["discount_percent"] == 15
    assert data["awg_quota_gb"] == (None if params["kind"] == "proxy" else AWG_BASE_GB + params["awg_extra_gb"])
    checkout = client.post("/api/tg/checkout", json={**params, "method": "stars"})
    assert checkout.status_code == 200
    assert checkout.json()["code"] == code
    assert checkout.json()["stars"] == data["stars"]
    assert invoices[0][0] == code and invoices[0][1]["stars"] == data["stars"]
    assert invoices[0][3] == "miniapp-quote-123456789012"
    statement, args = stored_quotes[0]
    assert "INSERT INTO checkout_quotes" in statement
    assert args[:4] == ["miniapp-quote-123456789012", 123, "stars", code]
    snapshot = json.loads(args[4])
    assert snapshot["base_code"] == miniapp_pricing.resolve_purchase(code)["base_code"]
    assert snapshot["tariff"]["stars"] == data["stars"]


@pytest.mark.parametrize("extra,months,target", [(2, 3, 5), (2, 0, 5), (0, 2, 3)])
def test_upgrade_uses_live_current_limit_and_remaining_days(purchase_routes, extra, months, target):
    client, user, invoices, _ = purchase_routes
    user.update(access_type="premium", subscription_device_limit=3,
                subscription_tariff_code="plus", subscription_expires_at=NOW + timedelta(days=45))
    params = {"kind": "upgrade", "extra": extra, "months": months}
    quote = client.get("/api/tg/quote", params=params)
    assert quote.status_code == 200
    data = quote.json()
    expected_code = f"custom_upgrade_3_{target}_45_{months}"
    assert data["code"] == expected_code and data["devices"] == target
    assert data["name"] == miniapp_pricing.tariff_name_for_devices(target)
    expected = miniapp_pricing.upgrade_tariff(3, extra, 45, months)
    assert data["stars"] == expected["stars"] and data["rubles"] == expected["rubles"]
    checkout = client.post("/api/tg/checkout", json={**params, "method": "stars"})
    assert checkout.status_code == 200 and invoices[0][0] == expected_code


@pytest.mark.parametrize(
    "devices,name",
    [(1, "deytt./start"), (2, "deytt./custom"), (3, "deytt./plus"),
     (5, "deytt./pro"), (10, "deytt./family"), (15, "deytt./custom"),
     (20, "deytt./max"), (30, "deytt./ultra")],
)
def test_custom_quote_and_stars_snapshot_keep_device_based_name(purchase_routes, devices, name):
    client, _, invoices, stored_quotes = purchase_routes

    quote = client.get(
        "/api/tg/quote", params={"kind": "custom", "devices": devices, "months": 2},
    )
    checkout = client.post("/api/tg/checkout", json={
        "kind": "custom", "devices": devices, "months": 2, "method": "stars",
    })

    assert quote.status_code == 200 and quote.json()["name"] == name
    assert checkout.status_code == 200
    assert invoices[0][1]["name"] == name
    assert json.loads(stored_quotes[0][1][4])["tariff"]["name"] == name


@pytest.mark.parametrize("params,status,error", [
    ({"kind": "upgrade", "months": 0, "extra": 0}, 400, "bad_custom_params"),
    ({"kind": "upgrade", "months": 1, "extra": 28}, 400, "devices_max"),
    ({"kind": "upgrade", "months": 1, "proxy_gb": 10}, 400, "addons_unavailable"),
    ({"kind": "add_time", "months": 1, "awg_extra_gb": 10}, 400, "addons_unavailable"),
    ({"kind": "proxy", "months": 1, "proxy_gb": 10, "awg_extra_gb": 10}, 400, "bad_proxy_params"),
    ({"kind": "proxy", "months": 1}, 400, "bad_proxy_params"),
    ({"kind": "custom", "devices": 3, "months": 1}, 409, "subscription_active_extend_only"),
])
def test_ineligible_purchase_rejected_before_invoice(purchase_routes, params, status, error):
    client, user, invoices, _ = purchase_routes
    user.update(access_type="premium", subscription_device_limit=3,
                subscription_tariff_code="plus", subscription_expires_at=NOW + timedelta(days=45))
    response = client.post("/api/tg/checkout", json=params)
    assert response.status_code == status and response.json()["error"] == error
    assert not invoices


@pytest.mark.parametrize("overrides,error", [
    ({"access_type": "none"}, "extend_unavailable"),
    ({"subscription_expires_at": NOW - timedelta(days=1)}, "extend_unavailable"),
    ({"subscription_expires_at": None}, "extend_unavailable"),
    ({"subscription_unlimited_devices": True}, "unlimited_devices_plan"),
])
def test_upgrade_cannot_bypass_subscription_state(purchase_routes, overrides, error):
    client, user, invoices, _ = purchase_routes
    user.update(access_type="premium", subscription_device_limit=3,
                subscription_tariff_code="plus", subscription_expires_at=NOW + timedelta(days=45))
    user.update(overrides)
    response = client.get("/api/tg/quote", params={"kind": "upgrade", "months": 1})
    assert response.status_code == 409 and response.json()["error"] == error
    assert not invoices


@pytest.mark.parametrize("field", ["proxy_gb", "awg_extra_gb"])
def test_invalid_quote_addon_returns_validation_error(purchase_routes, field):
    client, _, invoices, _ = purchase_routes
    response = client.get("/api/tg/quote", params={"kind": "preset", "plan": "plus", field: 15})
    assert response.status_code == 422 and not invoices


def test_new_purchases_keep_auth_block_channel_and_rate_guards(purchase_routes, monkeypatch):
    client, user, invoices, _ = purchase_routes
    body = {"kind": "proxy", "months": 1, "proxy_gb": 10}
    user["blocked_at"] = NOW
    assert client.post("/api/tg/checkout", json=body).status_code == 403
    user["blocked_at"] = None

    async def channel_denied(tg_id):
        return False

    monkeypatch.setattr(catalog, "_channel_gate_ok", channel_denied)
    response = client.post("/api/tg/checkout", json=body)
    assert response.status_code == 403 and response.json()["error"] == "channel_required"
    monkeypatch.setattr(catalog, "check_rate_limit", lambda *args, **kwargs: False)
    assert client.post("/api/tg/checkout", json=body).status_code == 429

    async def unauthenticated(request):
        return None, catalog._err(401, "unauthorized")

    monkeypatch.setattr(catalog, "_require_tg_id", unauthenticated)
    assert client.get("/api/tg/quote", params=body).status_code == 401
    assert client.post("/api/tg/checkout", json=body).status_code == 401
    assert not invoices


def test_tariff_catalog_exposes_existing_addon_prices(purchase_routes):
    client, _, _, _ = purchase_routes
    response = client.get("/api/tg/tariffs")
    assert response.status_code == 200
    data = response.json()
    assert [item["code"] for item in data["tariffs"]] == [
        "start", "plus", "pro", "family", "max", "ultra",
    ]
    assert data["custom"]["min_devices"] == 1
    assert data["custom"]["max_devices"] == 30
    assert len(data["custom"]["prices"]) == 30
    assert data["addons"]["proxy"]["monthly_10gb"] == proxy_addon_quote(10, 1)
    assert data["addons"]["awg"]["monthly_10gb"] == awg_addon_quote(10, 1)
    assert data["addons"]["awg"]["base_gb"] == AWG_BASE_GB


def test_miniapp_tariff_api_quote_and_stars_snapshot_share_current_catalog(
    purchase_routes, monkeypatch,
):
    from app.tariff_prices import default_catalog

    client, _, invoices, saved_quotes = purchase_routes
    prices = default_catalog()
    prices["presets"]["pro"] = {"rubles": 211, "stars": 281}
    prices["custom"]["5"] = {"rubles": 211, "stars": 281}

    async def load_catalog():
        return {"prices": prices, "revision": 4, "updated_at": None}

    monkeypatch.setattr(catalog, "load_catalog", load_catalog)
    catalog_data = client.get("/api/tg/tariffs").json()
    assert next(item for item in catalog_data["tariffs"] if item["code"] == "pro")["rubles"] == 211
    assert catalog_data["custom"]["prices"]["5"]["stars"] == 281

    quote = client.get("/api/tg/quote", params={"kind": "preset", "plan": "pro"}).json()
    checkout = client.post(
        "/api/tg/checkout", json={"kind": "preset", "plan": "pro", "method": "stars"},
    )
    assert quote["rubles"] == 211 and quote["stars"] == 281
    assert checkout.status_code == 200 and checkout.json()["stars"] == quote["stars"]
    assert invoices[0][1]["rubles"] == quote["rubles"]
    assert json.loads(saved_quotes[0][1][4])["tariff"]["stars"] == quote["stars"]


@pytest.fixture
def proxy_routes(monkeypatch):
    user = {"tg_id": 123, "access_type": "premium", "blocked_at": None,
            "subscription_expires_at": None}
    calls = []
    status = {"plan_id": 7, "quota_bytes": 100 * plans.PROXY_GB,
              "expires_at": "2026-11-14 12:00:00", "keys": []}

    async def require_owner(request):
        return 123, None

    async def fetch_owner(tg_id):
        assert tg_id == 123
        return user or None

    async def channel_ok(tg_id):
        assert tg_id == 123
        return True

    async def issue(db, **kwargs):
        calls.append(kwargs)
        return {"plan_id": 7}

    async def plan_status(db, tg_id):
        assert tg_id == 123
        return status

    monkeypatch.setattr(proxy, "_require_tg_id", require_owner)
    monkeypatch.setattr(proxy, "_fetch_user", fetch_owner)
    monkeypatch.setattr(proxy, "_channel_gate_ok", channel_ok)
    monkeypatch.setattr(proxy, "check_rate_limit", lambda *args, **kwargs: True)
    monkeypatch.setattr(proxy.mtproxy, "issue_plan", issue)
    monkeypatch.setattr(proxy.mtproxy, "plan_status", plan_status)
    app = FastAPI()
    proxy.register(app)
    with TestClient(app) as client:
        yield client, user, calls, status


def test_proxy_grant_uses_owner_and_fixed_self_entitlements(proxy_routes):
    client, _, calls, status = proxy_routes
    response = client.post("/api/tg/proxy/grant", json={
        "tg_id": 999, "months": 36, "quota_gb": 10000, "note": "paid",
        "unlimited_time": True, "unlimited_traffic": True,
    })
    assert response.status_code == 200 and response.json() == {"ok": True, "proxy": status}
    assert calls == [{"tg_id": 123, "months": 1, "note": "self",
                      "quota_bytes": proxy.settings.mtproxy_plan_default_gb * plans.PROXY_GB}]


@pytest.mark.parametrize("overrides,status,error", [
    ({"blocked_at": NOW}, 403, "blocked"),
    ({"access_type": "trial"}, 409, "proxy_grant_subscription_required"),
    ({"access_type": "none"}, 409, "proxy_grant_subscription_required"),
    ({"subscription_expires_at": NOW - timedelta(days=1)}, 409, "proxy_grant_subscription_required"),
])
def test_proxy_grant_requires_unblocked_active_premium(proxy_routes, overrides, status, error):
    client, user, calls, _ = proxy_routes
    user.update(overrides)
    response = client.post("/api/tg/proxy/grant")
    assert response.status_code == status and response.json()["error"] == error
    assert not calls


def test_proxy_grant_keeps_auth_channel_registration_and_rate_guards(proxy_routes, monkeypatch):
    client, user, calls, _ = proxy_routes

    async def denied(tg_id):
        return False

    monkeypatch.setattr(proxy, "_channel_gate_ok", denied)
    response = client.post("/api/tg/proxy/grant")
    assert response.status_code == 403 and response.json()["error"] == "channel_required"
    user.clear()
    assert client.post("/api/tg/proxy/grant").status_code == 404
    monkeypatch.setattr(proxy, "check_rate_limit", lambda *args, **kwargs: False)
    assert client.post("/api/tg/proxy/grant").status_code == 429

    async def unauthenticated(request):
        return None, catalog._err(401, "unauthorized")

    monkeypatch.setattr(proxy, "_require_tg_id", unauthenticated)
    assert client.post("/api/tg/proxy/grant").status_code == 401
    assert not calls


def test_proxy_grant_surfaces_shared_helper_denial_without_claiming_success(proxy_routes, monkeypatch):
    client, _, _, _ = proxy_routes

    async def already_claimed(db, **kwargs):
        raise RuntimeError("бесплатная выдача прокси уже использована")

    monkeypatch.setattr(proxy.mtproxy, "issue_plan", already_claimed)
    response = client.post("/api/tg/proxy/grant")
    assert response.status_code == 409 and response.json()["error"] == "proxy_grant_unavailable"


def test_proxy_grant_requires_persisted_entitlement_snapshot(proxy_routes, monkeypatch):
    client, _, _, _ = proxy_routes

    async def missing_plan(db, tg_id):
        return None

    monkeypatch.setattr(proxy.mtproxy, "plan_status", missing_plan)
    response = client.post("/api/tg/proxy/grant")
    assert response.status_code == 502 and response.json()["error"] == "proxy_grant_unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("already_active", [True, False])
async def test_shared_self_grant_rejects_active_or_historical_claim_before_writes(monkeypatch, already_active):
    commands = []

    class Query:
        def __init__(self, row):
            self.row = row

        async def fetchone(self):
            return self.row

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def transaction(self):
            return self

        async def execute(self, sql, params):
            commands.append((sql, params))
            if "FROM tg_users" in sql:
                return Query(("premium", None, None))
            if "status='active'" in sql:
                return Query((7, 1, NOW, 8, NOW, None, None, 0, None) if already_active else None)
            if "self_grant_claimed_at IS NOT NULL" in sql:
                return Query((1,))
            raise AssertionError("unexpected query before denying self grant")

    class Database:
        def connect(self):
            return Connection()

    async def ready_servers(connection):
        return [{"id": 1, "mtproxy_installed_at": NOW}]

    monkeypatch.setattr(plans, "_list_enabled_servers", ready_servers)
    with pytest.raises(RuntimeError, match="бесплатная выдача прокси уже использована"):
        await plans.issue_plan(Database(), tg_id=123, quota_bytes=10 * plans.PROXY_GB, months=1, note="self")
    assert commands and all(sql.lstrip().startswith("SELECT") for sql, _ in commands)
    assert all(params == (123,) for _, params in commands)
    assert "FROM tg_users" in commands[0][0] and "FOR UPDATE" in commands[0][0]
