"""End-to-end contracts for tariffs, renewals, add-ons, and both payment rails."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage

from config import CUSTOM_TARIFFS_BY_DEVICES, TARIFFS
from handlers import subscription
from handlers._subscription import pricing as pricing_module
from keyboards import custom_subscription_kb, platega_payment_kb
from tariff_catalog import (
    CUSTOM_MAX_DEVICES,
    PRESET_ORDER,
    RENEWAL_CUSTOM_DEVICE_PRICES,
    tariff_name_for_devices,
)


class FakeCallback:
    def __init__(self, data="menu_subscription", tg_id=101, chat_id=101):
        self.data = data
        self.from_user = SimpleNamespace(id=tg_id, username="buyer")
        self.message = SimpleNamespace(chat=SimpleNamespace(id=chat_id))
        self.bot = SimpleNamespace()
        self.answers = []

    async def answer(self, *args, **kwargs):
        self.answers.append((args, kwargs))


class FakeState:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.state = None

    async def set_data(self, data):
        self.data = dict(data)

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def set_state(self, state):
        self.state = state

    async def clear(self):
        self.data.clear()
        self.state = None


def callback_values(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


def checkout_quote(code, tariff):
    return {
        "purchase_code": code,
        "purchase": {
            "base_code": code, "tariff": dict(tariff),
            "proxy_addon": None, "awg_addon": None,
        },
    }


def test_manual_custom_and_renewal_names_follow_the_device_grid():
    assert tuple(TARIFFS) == PRESET_ORDER == (
        "start", "plus", "pro", "family", "max", "ultra",
    )
    assert [TARIFFS[code]["devices"] for code in PRESET_ORDER] == [1, 3, 5, 10, 20, 30]

    for devices in range(1, CUSTOM_MAX_DEVICES + 1):
        expected_name = tariff_name_for_devices(devices)
        manual = subscription._tariff(f"custom_{devices}_6")
        renewal = subscription._tariff(f"custom_add_time_{devices}_6")
        assert manual["name"] == renewal["name"] == expected_name
        assert manual["rubles"] == (
            CUSTOM_TARIFFS_BY_DEVICES[devices]["rubles"]
            + RENEWAL_CUSTOM_DEVICE_PRICES[devices]["rubles"] * 5
        )

    assert subscription._device_addon_tariff(9, 10, 30)["name"] == "deytt./family"
    assert subscription._upgrade_tariff(19, 1, 30, 3)["name"] == "deytt./max"


@pytest.mark.asyncio
async def test_manual_constructor_displays_the_resolved_preset_name(monkeypatch):
    from handlers._subscription import custom_plan

    monkeypatch.setattr(
        custom_plan.pricing, "resolve_user_purchase",
        AsyncMock(return_value={"tariff": {"name": "deytt./family", "rubles": 299}}),
    )
    text = await custom_plan._custom_selector_text("ru", 10, 1, 0, 101)

    assert "<b>deytt./family</b>" in text


@pytest.mark.parametrize(
    ("device_limit", "tariff_code", "expected_name"),
    [(1, "custom_1_6", "deytt./start"), (10, "ultra", "deytt./family"),
     (20, "custom_20_6", "deytt./max"), (30, "ultra", "deytt./ultra")],
)
def test_existing_subscription_name_uses_its_saved_device_limit(
    device_limit, tariff_code, expected_name,
):
    user = {
        "subscription_tariff_code": tariff_code,
        "subscription_device_limit": device_limit,
    }
    assert subscription._subscription_name(user) == expected_name


def test_unlimited_subscription_keeps_ultra_name():
    user = {
        "subscription_tariff_code": None,
        "subscription_device_limit": None,
        "subscription_unlimited_devices": True,
    }
    assert subscription._subscription_name(user) == "deytt./ultra"


def test_every_preset_and_custom_tariff_has_exact_positive_payment_amounts():
    assert tuple(TARIFFS) == PRESET_ORDER
    for code, expected_devices in zip(PRESET_ORDER, (1, 3, 5, 10, 20, 30)):
        tariff = subscription._tariff(code)
        assert tariff == TARIFFS[code]
        assert tariff["devices"] == expected_devices
        assert tariff["months"] == 1
        assert tariff["rubles"] > 0
        assert tariff["stars"] > 0

    for devices in range(1, CUSTOM_MAX_DEVICES + 1):
        monthly = CUSTOM_TARIFFS_BY_DEVICES[devices]
        renewal = RENEWAL_CUSTOM_DEVICE_PRICES[devices]
        for months in range(1, 7):
            tariff = subscription._tariff(f"custom_{devices}_{months}")
            assert tariff["devices"] == devices
            assert tariff["months"] == months
            assert tariff["rubles"] == monthly["rubles"] + renewal["rubles"] * (months - 1)
            assert tariff["stars"] == monthly["stars"] + renewal["stars"] * (months - 1)
    assert subscription._tariff("custom_1_37") is None


def test_every_supported_addon_price_is_positive_and_preserves_entitlement():
    for current in range(1, CUSTOM_MAX_DEVICES):
        for target in range(current + 1, CUSTOM_MAX_DEVICES + 1):
            for days in (1, 30, 365, 1095):
                tariff = subscription._tariff(
                    f"custom_add_devices_{current}_{target}_{days}"
                )
                assert tariff["kind"] == "devices"
                assert tariff["device_limit"] == target
                assert tariff["months"] == 0
                assert tariff["preserve_expiry"] is True
                assert tariff["rubles"] > 0 and tariff["stars"] > 0

    for devices in range(1, CUSTOM_MAX_DEVICES + 1):
        for months in range(1, 7):
            tariff = subscription._tariff(f"custom_add_time_{devices}_{months}")
            assert tariff["kind"] == "time"
            assert tariff["device_limit"] == devices
            assert tariff["months"] == months
            assert tariff["preserve_expiry"] is False
    assert subscription._tariff("custom_add_time_1_37") is None


@pytest.mark.parametrize(
    ("code", "limit"),
    [("start", 1), ("plus", 3), ("pro", 5), ("family", 10),
     ("max", 20), ("ultra", 30), ("custom_7_6", 7)],
)
@pytest.mark.asyncio
async def test_every_purchase_passes_the_device_limit_to_atomic_activation(code, limit):
    calls = []

    async def record(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    tariff = subscription._tariff(code)
    assert await subscription._record_purchase(record, 1, "charge", code, 99, tariff)
    assert calls[0][1]["device_limit"] == limit
    assert calls[0][1]["preserve_expiry"] is False


@pytest.mark.asyncio
async def test_device_addon_keeps_expiry_and_time_addon_extends_it():
    calls = []

    async def record(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    device_code = "custom_add_devices_3_5_21"
    await subscription._record_purchase(
        record, 1, "device-charge", device_code, 28, subscription._tariff(device_code)
    )
    assert calls[-1][0][2] == "custom_5_1"
    assert calls[-1][0][4] == 0
    assert calls[-1][1] == {"device_limit": 5, "preserve_expiry": True}

    time_code = "custom_add_time_5_6"
    await subscription._record_purchase(
        record, 1, "time-charge", time_code, 894, subscription._tariff(time_code)
    )
    assert calls[-1][0][2] == "custom_5_1"
    assert calls[-1][0][4] == 6
    assert calls[-1][1] == {"device_limit": 5, "preserve_expiry": False}


def test_upgrade_tariff_prices_device_gap_prorated_plus_full_months():
    p1 = RENEWAL_CUSTOM_DEVICE_PRICES[1]
    p3 = RENEWAL_CUSTOM_DEVICE_PRICES[3]

    tariff = subscription._upgrade_tariff(1, 2, 20, 6)
    assert tariff["rubles"] == max(
        1, ceil((p3["rubles"] - p1["rubles"]) * 20 / 30)
    ) + p3["rubles"] * 6
    assert tariff["stars"] == max(
        1, ceil((p3["stars"] - p1["stars"]) * 20 / 30)
    ) + p3["stars"] * 6
    assert tariff["devices"] == 3
    assert tariff["device_limit"] == 3
    assert tariff["months"] == 6
    assert tariff["preserve_expiry"] is False
    assert tariff["kind"] == "upgrade"
    assert tariff["name"] == "deytt./plus"

    # Только месяцы без новых устройств: полная стоимость целевого тарифа.
    time_only = subscription._upgrade_tariff(3, 0, 20, 1)
    assert time_only["rubles"] == p3["rubles"]
    assert time_only["stars"] == p3["stars"]
    assert time_only["months"] == 1
    assert time_only["device_limit"] == 3

    # Только устройства: дроблится по остатку срока, минимум 1 единица валюты.
    devices_only = subscription._upgrade_tariff(3, 1, 20, 0)
    p4 = RENEWAL_CUSTOM_DEVICE_PRICES[4]
    assert devices_only["rubles"] == max(
        1, ceil((p4["rubles"] - p3["rubles"]) * 20 / 30)
    )
    assert devices_only["stars"] == max(
        1, ceil((p4["stars"] - p3["stars"]) * 20 / 30)
    )
    assert devices_only["months"] == 0


def test_upgrade_tariff_rejects_out_of_contract_combinations():
    assert subscription._upgrade_tariff(3, 0, 20, 0) is None
    assert subscription._upgrade_tariff(3, -1, 20, 1) is None
    assert subscription._upgrade_tariff(29, 2, 20, 1) is None
    assert subscription._upgrade_tariff(29, 1, 20, 1)["device_limit"] == 30
    assert subscription._upgrade_tariff(0, 1, 20, 1) is None
    assert subscription._upgrade_tariff(3, 1, 20, 37) is None
    assert subscription._upgrade_tariff(3, 1, 20, -1) is None


def test_device_addon_and_upgrade_enforces_acquiring_minimum_rubles():
    tariff = subscription._device_addon_tariff(1, 2, 1)
    assert tariff["rubles"] == 20
    assert tariff["stars"] == 2
    upgrade = subscription._upgrade_tariff(1, 1, 10, 0)
    assert upgrade["rubles"] == 20


def test_tariff_parses_upgrade_codes_as_upgrade_tariff():
    assert subscription._tariff("custom_upgrade_1_3_20_6") == \
        subscription._upgrade_tariff(1, 2, 20, 6)
    assert subscription._tariff("custom_upgrade_1_3_20_37") is None
    assert subscription._tariff("custom_upgrade_3_3_20_1") == \
        subscription._upgrade_tariff(3, 0, 20, 1)
    assert subscription._tariff("custom_upgrade_3_3_20_0") is None
    assert subscription._tariff("custom_upgrade_9_31_20_1") is None


@pytest.mark.asyncio
async def test_upgrade_purchase_records_custom_target_code_and_added_months():
    calls = []

    async def record(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    code = "custom_upgrade_2_5_15_3"
    tariff = subscription._tariff(code)
    assert tariff["kind"] == "upgrade"
    assert await subscription._record_purchase(record, 1, "charge", code, 4242, tariff)
    # Запись подписки — чистый base-код с целевым лимитом и сроком в месяцах.
    assert calls[-1][0][2] == "custom_5_1"
    assert calls[-1][0][4] == 3
    assert calls[-1][1] == {
        "device_limit": 5, "preserve_expiry": False, "device_upgrade": (2, 15),
    }


@pytest.mark.parametrize(
    ("code", "limit"),
    [("start", 1), ("plus", 3), ("pro", 5), ("family", 10), ("max", 20), ("ultra", 10)],
)
def test_preset_device_limit_is_resolved_even_for_old_rows_without_snapshot(code, limit):
    user = {
        "access_type": "premium",
        "subscription_expires_at": utcnow() + timedelta(days=20),
        "subscription_tariff_code": code,
        "subscription_device_limit": None,
    }
    assert subscription._subscription_device_limit(user) == limit


@pytest.mark.asyncio
@pytest.mark.parametrize("bonus", [0, 6])
async def test_active_promo_or_preset_subscription_opens_management_screen(monkeypatch, bonus):
    expiry = utcnow() + timedelta(days=20)
    user = {
        "lang": "ru",
        "access_type": "premium",
        "subscription_expires_at": expiry,
        "subscription_tariff_code": "plus",
        "subscription_device_limit": 3,
        "subscription_bonus_devices": bonus,
    }
    callback = FakeCallback()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.Database, "get_user", AsyncMock(return_value=user))
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

    await subscription.show_tariffs(callback)

    text = send.await_args.args[2]
    markup = send.await_args.kwargs["reply_markup"]
    assert "deytt./plus" in text
    assert f"устройств: {3 + bonus}" in text
    assert subscription._subscription_device_limit(user) == 3
    assert expiry.strftime("%d.%m.%Y") in text
    assert callback_values(markup) == ["custom_change_plan", "back_main"]


@pytest.mark.asyncio
async def test_legacy_addon_buttons_are_gone_but_codes_still_resolve(monkeypatch):
    # Кнопок «добавить устройства»/«продлить срок» больше нет, но платёжные
    # коды парсятся: незавершённые счета должны оплableваться.
    tariff = subscription._tariff("custom_add_devices_3_5_21")
    assert tariff["kind"] == "devices"
    assert tariff["device_limit"] == 5
    assert tariff["preserve_expiry"] is True
    assert subscription._tariff("custom_add_time_5_6")["kind"] == "time"


@pytest.mark.asyncio
@pytest.mark.parametrize("current", [3, CUSTOM_MAX_DEVICES])
async def test_change_custom_plan_opens_upgrade_constructor_for_premium_user(monkeypatch, current):
    expiry = utcnow() + timedelta(days=20)
    user = {
        "lang": "ru",
        "access_type": "premium",
        "subscription_expires_at": expiry,
        "subscription_tariff_code": "plus",
        "subscription_device_limit": current,
    }
    callback = FakeCallback("custom_change_plan")
    state = FakeState()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.Database, "get_user", AsyncMock(return_value=user))
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

    await subscription.change_custom_plan(callback, state)

    assert int(state.data["upgrade_current"]) == current
    assert int(state.data["upgrade_extra"]) == 0
    assert int(state.data["upgrade_months"]) == 0
    text = send.await_args.args[2]
    assert "<b>доплата: 0 ₽</b>" in text
    assert "нажимайте «+»" in text
    assert "сразу после оплаты" not in text
    assert int(state.data["upgrade_days"]) >= 1
    assert state.data["upgrade_expires_label"] == expiry.strftime("%d.%m.%Y")
    assert callback_values(send.await_args.kwargs["reply_markup"]) == [
        "custom_upgrade_devices_adjust_-1", "custom_noop", "custom_upgrade_devices_adjust_1",
        "custom_upgrade_months_adjust_-1", "custom_noop", "custom_upgrade_months_adjust_1",
        "custom_upgrade_confirm", "menu_subscription",
    ]
    send.reset_mock()
    await subscription.confirm_custom_upgrade(callback, state)
    assert callback.answers[-1][1]["show_alert"] is True
    send.assert_not_awaited()
    assert state.data["upgrade_current"] == current


@pytest.mark.asyncio
async def test_change_custom_plan_is_blocked_without_an_expiring_subscription(monkeypatch):
    for user in (
        None,
        {"access_type": "premium", "subscription_expires_at": None,
         "subscription_tariff_code": None, "subscription_device_limit": None},
    ):
        callback = FakeCallback("custom_change_plan")
        state = FakeState()
        send = AsyncMock(return_value=1)
        monkeypatch.setattr(subscription.Database, "get_user", AsyncMock(return_value=user))
        monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

        await subscription.change_custom_plan(callback, state)

        assert callback.answers[-1][1]["show_alert"] is True
        assert state.data == {}
        send.assert_not_awaited()


@pytest.mark.asyncio
async def test_unlimited_grant_never_crashes_or_offers_meaningless_addons(monkeypatch):
    user = {
        "lang": "ru", "access_type": "premium",
        "subscription_expires_at": None,
        "subscription_tariff_code": None,
        "subscription_device_limit": None,
    }
    callback = FakeCallback()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.Database, "get_user", AsyncMock(return_value=user))
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

    await subscription.show_tariffs(callback)

    assert callback_values(send.await_args.kwargs["reply_markup"]) == ["back_main"]
    assert "без ограничения срока" in send.await_args.args[2]


def test_external_payment_button_is_a_direct_https_url():
    markup = platega_payment_kb("https://pay.example/checkout", "ru", "pro")
    button = markup.inline_keyboard[0][0]
    assert button.url == "https://pay.example/checkout"
    assert button.callback_data is None


def test_management_keyboard_hides_actions_that_cannot_be_fulfilled():
    assert callback_values(custom_subscription_kb("ru", can_change_plan=False)) == ["back_main"]
    assert callback_values(custom_subscription_kb("ru", can_change_plan=True)) == [
        "custom_change_plan", "back_main",
    ]


@pytest.mark.asyncio
async def test_precheckout_rejects_changed_amount_for_every_tariff(monkeypatch):
    codes = list(TARIFFS) + [
        f"custom_{devices}_{months}"
        for devices in range(1, CUSTOM_MAX_DEVICES + 1)
        for months in range(1, 7)
    ]
    for code in codes:
        tariff = subscription._tariff(code)
        monkeypatch.setattr(
            subscription._pricing, "resolve_checkout_reference",
            AsyncMock(return_value=(code, {"tariff": tariff}, "quote-id")),
        )
        query = SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:quote-id",
            currency="XTR", total_amount=tariff["stars"], answer=AsyncMock(),
        )
        await subscription.approve_checkout(query)
        query.answer.assert_awaited_once_with(ok=True, error_message=ANY)

        query.answer.reset_mock()
        query.total_amount += 1
        await subscription.approve_checkout(query)
        query.answer.assert_awaited_once_with(ok=False, error_message=ANY)


@pytest.mark.asyncio
async def test_checkout_reference_uses_the_persisted_purchase_snapshot(monkeypatch):
    quote_id = "9HKL45rQXC7jB0Kz4w2Zqf8A"
    purchase = {
        "base_code": "pro",
        "tariff": {"name": "deytt./pro", "devices": 5, "months": 1, "rubles": 179, "stars": 238},
        "proxy_addon": None,
        "awg_addon": None,
    }
    get_quote = AsyncMock(return_value={"purchase_code": "pro", "purchase": purchase})
    current_catalog = AsyncMock(side_effect=AssertionError("quote must not be re-resolved"))
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", get_quote)
    monkeypatch.setattr(pricing_module, "resolve_user_purchase", current_catalog)

    reference = await pricing_module.resolve_checkout_reference(
        f"q:{quote_id}", 101, "stars",
    )

    assert reference == ("pro", purchase, quote_id)
    get_quote.assert_awaited_once_with(quote_id, 101, "stars")
    current_catalog.assert_not_awaited()


@pytest.mark.asyncio
async def test_checkout_reference_keeps_legacy_tariff_payloads(monkeypatch):
    get_quote = AsyncMock(side_effect=AssertionError("legacy payload has no quote"))
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", get_quote)
    monkeypatch.setattr(pricing_module, "active_promo_discount_percent", AsyncMock(return_value=0))

    reference = await pricing_module.resolve_checkout_reference("pro", 101, "stars")

    assert reference[0] == "pro" and reference[2] is None
    assert (reference[1]["tariff"]["devices"], reference[1]["tariff"]["rubles"],
            reference[1]["tariff"]["stars"]) == (5, 179, 238)
    get_quote.assert_not_awaited()


@pytest.mark.parametrize("code", ["start", "plus", "pro", "ultra", "custom_4_6"])
@pytest.mark.asyncio
async def test_successful_stars_payment_uses_exact_catalog_contract(monkeypatch, code):
    tariff = subscription._tariff(code)
    quote_id = "quote-id-123456789012"
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=(
        {**checkout_quote(code, tariff), "quote_id": quote_id}
    )))
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    notify_support = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", notify_support)
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    grants = AsyncMock()
    monkeypatch.setattr(subscription._stars.grants, "issue_paid_plans", grants)
    message = SimpleNamespace(
        successful_payment=SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:{quote_id}",
            currency="XTR", total_amount=tariff["stars"],
            telegram_payment_charge_id=f"charge-{code}",
        ),
        from_user=SimpleNamespace(id=101), bot=SimpleNamespace(),
        chat=SimpleNamespace(id=101),
    )

    await subscription.accept_successful_payment(message)

    record.assert_awaited_once()
    assert record.await_args.args[:5] == (
        101, f"charge-{code}", code, tariff["stars"], tariff["months"],
    )
    assert record.await_args.kwargs["device_limit"] == tariff["devices"]
    assert record.await_args.kwargs["checkout_quote_id"] == quote_id
    assert callback_values(send.await_args.kwargs["reply_markup"]) == [
        "menu_subscription", "back_main",
    ]
    grants.assert_awaited_once()
    assert grants.await_args.args[4]["proxy_addon"] is None
    assert notify_support.await_args.kwargs["provider"] == "Telegram Stars"
    assert notify_support.await_args.kwargs["status"] == "Оплачен"


@pytest.mark.asyncio
async def test_stars_success_uses_frozen_quote_and_links_payment(monkeypatch):
    quote_id = "frozen-quote-123456789012"
    purchase = pricing_module.resolve_purchase("pro")
    purchase["tariff"] = {**purchase["tariff"], "stars": 17, "rubles": 13}
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value={
        "purchase_code": "pro", "purchase": purchase,
    }))
    monkeypatch.setattr(
        pricing_module, "resolve_user_purchase",
        AsyncMock(side_effect=AssertionError("a quote must not use current pricing")),
    )
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock(return_value=True))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    monkeypatch.setattr(subscription._stars.grants, "issue_paid_plans", AsyncMock())
    message = SimpleNamespace(
        successful_payment=SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:{quote_id}",
            currency="XTR", total_amount=17, telegram_payment_charge_id="frozen-stars",
        ),
        from_user=SimpleNamespace(id=101), bot=SimpleNamespace(),
        chat=SimpleNamespace(id=101),
    )

    await subscription.accept_successful_payment(message)

    assert record.await_args.args[3] == 17
    assert record.await_args.kwargs["checkout_quote_id"] == quote_id


@pytest.mark.asyncio
async def test_paid_stars_with_missing_quote_is_saved_for_review(monkeypatch):
    quote_id = "missing-quote-123456789"
    unmatched = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=None))
    monkeypatch.setattr(subscription.Database, "record_unmatched_paid_payment", unmatched)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock(return_value=True))
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock()
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    message = SimpleNamespace(
        successful_payment=SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:{quote_id}",
            currency="XTR", total_amount=17, telegram_payment_charge_id="missing-stars",
        ),
        from_user=SimpleNamespace(id=101), bot=SimpleNamespace(),
        chat=SimpleNamespace(id=101),
    )

    await subscription.accept_successful_payment(message)

    unmatched.assert_awaited_once_with(101, "missing-stars", 17, "XTR", "quote_missing", quote_id)
    assert "поддерж" in send.await_args.args[2].lower()


@pytest.mark.asyncio
async def test_duplicate_success_notification_does_not_send_access_twice(monkeypatch):
    tariff = subscription._tariff("pro")
    quote_id = "quote-id-123456789012"
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=(
        checkout_quote("pro", tariff)
    )))
    monkeypatch.setattr(subscription.Database, "record_paid_subscription", AsyncMock(return_value=False))
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value={
        "entitlement_status": "unknown", "reversed_at": None,
    }))
    log_action = AsyncMock()
    send = AsyncMock()
    monkeypatch.setattr(subscription.Database, "log_action", log_action)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    notify_support = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", notify_support)
    message = SimpleNamespace(
        successful_payment=SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:{quote_id}", currency="XTR",
            total_amount=tariff["stars"], telegram_payment_charge_id="duplicate",
        ),
        from_user=SimpleNamespace(id=101), bot=SimpleNamespace(), chat=SimpleNamespace(id=101),
    )

    await subscription.accept_successful_payment(message)

    log_action.assert_not_awaited()
    send.assert_not_awaited()
    notify_support.assert_awaited_once()


@pytest.mark.asyncio
async def test_confirmed_stars_payment_with_ungranted_entitlement_notifies_support(monkeypatch):
    tariff = subscription._tariff("pro")
    quote_id = "quote-id-123456789012"
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=(
        checkout_quote("pro", tariff)
    )))
    monkeypatch.setattr(subscription.Database, "record_paid_subscription", AsyncMock(return_value=False))
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value={
        "entitlement_status": "needs_review", "reversed_at": None,
    }))
    cleanup = AsyncMock()
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", cleanup)
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    notify_support = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", notify_support)
    send = AsyncMock()
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    grants = AsyncMock()
    monkeypatch.setattr(subscription._stars.grants, "issue_paid_plans", grants)
    message = SimpleNamespace(
        successful_payment=SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:{quote_id}", currency="XTR",
            total_amount=tariff["stars"], telegram_payment_charge_id="charge-review",
        ),
        from_user=SimpleNamespace(id=101), bot=SimpleNamespace(), chat=SimpleNamespace(id=101),
    )

    await subscription.accept_successful_payment(message)

    assert subscription.Database.fetchrow.await_args.args[0].startswith("SELECT entitlement_status")
    assert notify_support.await_args.kwargs["status"] == "Оплачен — начисление требует проверки"
    assert "поддерж" in send.await_args.args[2] or "поддерж" in send.await_args.args[2].lower()
    cleanup.assert_awaited_once_with(message.bot, message.chat.id)
    grants.assert_not_awaited()


class FakeRequest:
    def __init__(self, payload, headers=None):
        self.payload = payload
        self.headers = headers or {"X-MerchantId": "merchant", "X-Secret": "secret"}

    async def json(self):
        return self.payload


@pytest.mark.parametrize("customer_fee", [Decimal("0"), Decimal("3.92")])
@pytest.mark.parametrize("rounded", [False, True])
@pytest.mark.parametrize("code", ["start", "plus", "pro", "family", "max", "ultra", "custom_4_6", "custom_1_1", "custom_29_6"])
@pytest.mark.asyncio
async def test_confirmed_external_payment_uses_exact_catalog_contract(monkeypatch, code, customer_fee, rounded):
    import config

    tariff = subscription._tariff(code)
    quote_id = "quote-id-123456789012"
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=(
        checkout_quote(code, tariff)
    )))
    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_external_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value=None))
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    notify_support = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", notify_support)
    grants = AsyncMock()
    monkeypatch.setattr(subscription._platega.grants, "issue_paid_plans", grants)
    provider_amount = Decimal(str(tariff["rubles"]))
    total_paid = Decimal(ceil(provider_amount + customer_fee)) if rounded else provider_amount + customer_fee
    get_transaction = AsyncMock(return_value=SimpleNamespace(
        transaction_id=f"tx-{code}", status="CONFIRMED",
        amount=total_paid, currency="RUB",
        commission=customer_fee, commission_type=0,
        payload=json.dumps({"tg_id": 101, "tariff_code": code, "quote_id": quote_id}),
    ))
    monkeypatch.setattr(subscription._platega, "get_transaction", get_transaction)
    bot = SimpleNamespace(send_message=AsyncMock())
    request = FakeRequest({
        "id": f"tx-{code}", "status": "CONFIRMED", "amount": tariff["rubles"],
        "currency": "RUB",
    })

    response = await subscription.handle_platega_callback(request, bot)

    assert response.status == 200
    assert json.loads(response.body) == {"ok": True}
    record.assert_awaited_once()
    assert record.await_args.args[:5] == (
        101, f"tx-{code}", code, tariff["rubles"], tariff["months"],
    )
    assert record.await_args.kwargs["device_limit"] == tariff["devices"]
    assert record.await_args.kwargs["paid_amount"] == total_paid
    assert record.await_args.kwargs["currency"] == "RUB"
    assert record.await_args.kwargs["checkout_quote_id"] == quote_id
    bot.send_message.assert_awaited_once()
    get_transaction.assert_awaited_once_with(f"tx-{code}")
    assert tariff["name"] in bot.send_message.await_args.args[1]
    assert str(tariff["devices"]) in bot.send_message.await_args.args[1]
    assert callback_values(bot.send_message.await_args.kwargs["reply_markup"]) == [
        "menu_subscription", "back_main",
    ]
    grants.assert_awaited_once()
    assert grants.await_args.args[4]["proxy_addon"] is None
    assert notify_support.await_args.kwargs["provider"] == "Platega"
    assert notify_support.await_args.kwargs["status"] == "Оплачен"


@pytest.mark.asyncio
@pytest.mark.parametrize("quoted,amount,fee", [(16, "16", "0"), (16, "18", "1.28"), (20, "22", "1.60")])
async def test_confirmed_platega_quote_uses_frozen_snapshot(monkeypatch, quoted, amount, fee):
    import config

    quote_id = "platega-quote-123456789"
    purchase = pricing_module.resolve_purchase("pro")
    purchase["tariff"] = {**purchase["tariff"], "rubles": quoted, "stars": 17}
    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value={
        "purchase_code": "pro", "purchase": purchase,
    }))
    monkeypatch.setattr(
        pricing_module, "resolve_user_purchase",
        AsyncMock(side_effect=AssertionError("a quote must not use current pricing")),
    )
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_external_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value=None))
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock(return_value=True))
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    monkeypatch.setattr(subscription._platega.grants, "issue_paid_plans", AsyncMock())
    transaction = SimpleNamespace(
        transaction_id="frozen-platega", status="CONFIRMED", amount=Decimal(amount),
        currency="RUB", commission=Decimal(fee), commission_type=0,
        payload=json.dumps({"tg_id": 101, "tariff_code": "pro", "quote_id": quote_id}),
    )
    monkeypatch.setattr(subscription._platega, "get_transaction", AsyncMock(return_value=transaction))
    bot = SimpleNamespace(send_message=AsyncMock())

    response = await subscription.handle_platega_callback(FakeRequest({
        "id": "frozen-platega", "status": "CONFIRMED",
    }), bot)

    assert response.status == 200
    assert record.await_args.args[3] == quoted
    assert record.await_args.kwargs["paid_amount"] == Decimal(amount)
    assert record.await_args.kwargs["checkout_quote_id"] == quote_id


@pytest.mark.asyncio
async def test_paid_platega_with_missing_quote_is_saved_for_review(monkeypatch):
    import config

    quote_id = "missing-platega-123456"
    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=None))
    unmatched = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_unmatched_paid_payment", unmatched)
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value=None))
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock(return_value=True))
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    monkeypatch.setattr(subscription._platega, "get_transaction", AsyncMock(return_value=SimpleNamespace(
        transaction_id="missing-platega", status="CONFIRMED", amount=Decimal("13"),
        currency="RUB", commission=None, commission_type=None,
        payload=json.dumps({"tg_id": 101, "tariff_code": "pro", "quote_id": quote_id}),
    )))
    bot = SimpleNamespace(send_message=AsyncMock())

    response = await subscription.handle_platega_callback(FakeRequest({
        "id": "missing-platega", "status": "CONFIRMED",
    }), bot)

    assert response.status == 200
    unmatched.assert_awaited_once_with(
        101, "platega:missing-platega", Decimal("13"), "RUB", "quote_missing", quote_id,
    )
    bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_external_callback_rejects_bad_secret_and_unconfirmed_transaction(monkeypatch):
    import config

    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    record = AsyncMock()
    monkeypatch.setattr(subscription.Database, "record_external_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value=None))
    get_transaction = AsyncMock(return_value=SimpleNamespace(
        transaction_id="tx", status="PENDING",
        amount=Decimal(str(TARIFFS["pro"]["rubles"])), currency="RUB",
        payload=json.dumps({"tg_id": 101, "tariff_code": "pro"}),
    ))
    monkeypatch.setattr(subscription._platega, "get_transaction", get_transaction)
    payload = {
        "id": "tx", "status": "CONFIRMED", "amount": TARIFFS["pro"]["rubles"] + 1,
        "currency": "RUB",
    }

    unauthorized = await subscription.handle_platega_callback(
        FakeRequest(payload, {"X-MerchantId": "merchant", "X-Secret": "wrong"}),
        SimpleNamespace(),
    )
    unconfirmed = await subscription.handle_platega_callback(FakeRequest(payload), SimpleNamespace())

    assert unauthorized.status == 401
    assert unconfirmed.status == 400
    record.assert_not_awaited()


@pytest.mark.parametrize("commission,commission_type", [
    (None, None), (Decimal("1"), None), (Decimal("1"), 1),
    (Decimal("1"), 2), (Decimal("1"), False),
    (Decimal("2"), 0), (Decimal("-1"), 0),
    (Decimal("NaN"), 0), (Decimal("Infinity"), 0),
])
@pytest.mark.asyncio
async def test_external_callback_rejects_confirmed_payment_with_wrong_amount(monkeypatch, commission, commission_type):
    import config

    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    record = AsyncMock()
    unmatched = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_external_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "record_unmatched_paid_payment", unmatched)
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value=None))
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock(return_value=True))
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    monkeypatch.setattr(subscription._platega, "get_transaction", AsyncMock(return_value=SimpleNamespace(
        transaction_id="tx", status="CONFIRMED",
        amount=Decimal(str(TARIFFS["pro"]["rubles"] + 1)), currency="RUB",
        commission=commission, commission_type=commission_type,
        payload=json.dumps({"tg_id": 101, "tariff_code": "pro"}),
    )))

    response = await subscription.handle_platega_callback(FakeRequest({
        "id": "tx", "status": "CONFIRMED", "amount": TARIFFS["pro"]["rubles"],
        "currency": "RUB",
    }), SimpleNamespace(send_message=AsyncMock()))

    assert response.status == 200
    record.assert_not_awaited()
    unmatched.assert_awaited_once()
    assert unmatched.await_args.args[4] == "amount_mismatch"


@pytest.mark.asyncio
async def test_external_cancel_and_chargeback_are_acknowledged_and_reported(monkeypatch):
    import config

    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    notify_support = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", notify_support)
    revoke = AsyncMock(return_value=101)
    monkeypatch.setattr(subscription.Database, "revoke_external_paid_subscription", revoke)
    completed = AsyncMock()
    monkeypatch.setattr(subscription.Database, "complete_external_paid_reversal", completed, raising=False)
    revoke_plans = AsyncMock()
    monkeypatch.setattr(subscription._platega.admin_client, "revoke_user_plans", revoke_plans)
    log_action = AsyncMock()
    monkeypatch.setattr(subscription.Database, "log_action", log_action)
    monkeypatch.setattr(subscription._platega, "get_transaction", AsyncMock(side_effect=[
        SimpleNamespace(
            status="CANCELED", amount=Decimal("149"), currency="RUB",
            payload=json.dumps({"tg_id": 101, "tariff_code": "pro"}),
        ),
        SimpleNamespace(
            status="CHARGEBACKED", amount=Decimal("149"), currency="RUB",
            payload=json.dumps({"tg_id": 101, "tariff_code": "pro"}),
        ),
    ]))
    payload = {
        "id": "tx", "amount": 149, "currency": "RUB",
    }

    for status in ("CANCELED", "CHARGEBACKED"):
        response = await subscription.handle_platega_callback(
            FakeRequest({**payload, "status": status}), SimpleNamespace(),
        )
    assert response.status == 200
    assert revoke.await_args_list[0].args == ("tx",)
    assert revoke_plans.await_count == 2
    assert completed.await_count == 2
    assert revoke_plans.await_args_list[0].kwargs == {"reason": "platega:canceled"}
    assert log_action.await_count == 2
    assert [call.kwargs["status"] for call in notify_support.await_args_list] == [
        "Отменён", "Оспорен / chargeback",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [[], None, {"id": "tx", "status": []}, {"id": "", "status": "CONFIRMED"}])
async def test_platega_malformed_payload_returns_400(monkeypatch, body):
    import config

    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    lookup = AsyncMock()
    monkeypatch.setattr(subscription._platega, "get_transaction", lookup)

    response = await subscription.handle_platega_callback(FakeRequest(body), SimpleNamespace())

    assert response.status == 400
    lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_platega_retries_failed_plan_revocation_before_acknowledging(monkeypatch):
    import config

    platega = subscription._platega
    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(platega, "get_transaction", AsyncMock(return_value=SimpleNamespace(
        status="CHARGEBACKED", amount=Decimal("149"), currency="RUB",
        payload=json.dumps({"tg_id": 101, "tariff_code": "pro"}),
    )))
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock())
    monkeypatch.setattr(subscription.Database, "revoke_external_paid_subscription",
                        AsyncMock(side_effect=[101, 101, None]))
    completed = AsyncMock()
    monkeypatch.setattr(subscription.Database, "complete_external_paid_reversal", completed, raising=False)
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    revoke = AsyncMock(side_effect=[platega.admin_client.AdminPanelError("unavailable"), {}])
    monkeypatch.setattr(platega.admin_client, "revoke_user_plans", revoke)
    body = {"id": "tx", "status": "CHARGEBACKED"}

    first = await subscription.handle_platega_callback(FakeRequest(body), SimpleNamespace())
    assert first.status == 503
    completed.assert_not_awaited()
    second = await subscription.handle_platega_callback(FakeRequest(body), SimpleNamespace())
    third = await subscription.handle_platega_callback(FakeRequest(body), SimpleNamespace())
    assert second.status == third.status == 200
    completed.assert_awaited_once_with("tx")
    assert revoke.await_count == 2



@pytest.mark.parametrize("customer_fee", [Decimal("0"), Decimal("3.92")])
@pytest.mark.parametrize("tg_id, chat_available", [(101, True), (101, False), (10**15, False)])
@pytest.mark.asyncio
async def test_duplicate_external_callback_retries_missing_notification(monkeypatch, customer_fee, tg_id, chat_available):
    import config

    tariff = subscription._tariff("custom_2_1")
    quote_id = "quote-id-123456789012"
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value=(
        checkout_quote("custom_2_1", tariff)
    )))
    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(
        subscription.Database,
        "record_external_paid_subscription",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(side_effect=[
        {"entitlement_status": "recorded", "reversed_at": None}, None,
    ]))
    log_action = AsyncMock()
    monkeypatch.setattr(subscription.Database, "log_action", log_action)
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    notify_support = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", notify_support)
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    monkeypatch.setattr(subscription._platega, "get_transaction", AsyncMock(return_value=SimpleNamespace(
        transaction_id="tx", status="CONFIRMED", amount=Decimal(str(tariff["rubles"])) + customer_fee,
        commission=customer_fee, commission_type=0,
        currency="RUB", payload=json.dumps({
            "tg_id": tg_id, "tariff_code": "custom_2_1", "quote_id": quote_id,
        }),
    )))
    failure = None if chat_available else TelegramBadRequest(
        method=SendMessage(chat_id=tg_id, text="test"), message="chat not found",
    )
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=failure))

    response = await subscription.handle_platega_callback(FakeRequest({
        "id": "tx", "status": "CONFIRMED", "amount": tariff["rubles"], "currency": "RUB",
    }), bot)

    assert response.status == 200
    assert bot.send_message.await_count == (1 if tg_id == 101 else 0)
    if chat_available:
        log_action.assert_awaited_once_with(tg_id, "subscription_paid_platega_notified", "tx")
    else:
        log_action.assert_not_awaited()
    notify_support.assert_awaited_once()


@pytest.mark.asyncio
async def test_platega_worker_resumes_confirmed_reversal_without_another_webhook(monkeypatch):
    platega = subscription._platega
    monkeypatch.setattr(platega.Database, "fetch", AsyncMock(return_value=[
        {"tg_id": 101, "telegram_charge_id": "platega:tx"},
        {"tg_id": 102, "telegram_charge_id": "platega:newer-purchase"},
    ]))
    monkeypatch.setattr(platega.Database, "revoke_external_paid_subscription",
                        AsyncMock(side_effect=[101, None]))
    completed = AsyncMock()
    monkeypatch.setattr(platega.Database, "complete_external_paid_reversal", completed)
    monkeypatch.setattr(platega.Database, "log_action", AsyncMock())
    revoke = AsyncMock()
    monkeypatch.setattr(platega.admin_client, "revoke_user_plans", revoke)

    await platega.reconcile_platega_reversals()

    completed.assert_awaited_once_with("tx")
    revoke.assert_awaited_once_with(101, reason="platega:reversal-retry")


@pytest.mark.asyncio
async def test_grant_reconciler_rechecks_rows_after_reversal(monkeypatch):
    grants = subscription._platega.grants
    awg = AsyncMock()
    proxy = AsyncMock()
    monkeypatch.setattr(grants.admin_client, "issue_proxy_plan", proxy)
    monkeypatch.setattr(grants.admin_client, "issue_awg_plan", awg)
    monkeypatch.setattr(grants.Database, "fetch", AsyncMock(return_value=[
        {"operation_id": "platega:reversed", "tg_id": 101, "months": 1, "quota_gb": 30},
    ]))
    monkeypatch.setattr(grants.Database, "fetchrow", AsyncMock(return_value=None))

    await grants.reconcile_proxy_grants()

    proxy.assert_not_awaited()
    awg.assert_not_awaited()


@pytest.mark.asyncio
async def test_paid_grants_continue_when_telegram_rejects_customer_message(monkeypatch):
    grants = subscription._platega.grants
    proxy = AsyncMock(return_value={"issued": {}})
    awg = AsyncMock(return_value={"plan": {"extended": True}})
    finish_proxy, finish_awg = AsyncMock(), AsyncMock()
    monkeypatch.setattr(grants.admin_client, "issue_proxy_plan", proxy)
    monkeypatch.setattr(grants.admin_client, "issue_awg_plan", awg)
    monkeypatch.setattr(grants, "_enqueue_proxy_grant", AsyncMock())
    monkeypatch.setattr(grants, "_enqueue_awg_grant", AsyncMock())
    monkeypatch.setattr(grants, "_finish_proxy_grant", finish_proxy)
    monkeypatch.setattr(grants, "_finish_awg_grant", finish_awg)
    monkeypatch.setattr(grants.Database, "reward_referral_on_payment", AsyncMock(return_value=None))
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=TelegramBadRequest(
        method=SendMessage(chat_id=101, text="test"), message="chat not found",
    )))

    await grants.issue_paid_plans(bot, 101, 101, "ru", {
        "tariff": {"months": 1, "awg_quota_gb": 30},
        "proxy_addon": {"months": 1, "gb": 50},
    }, operation_id="platega:test")

    proxy.assert_awaited_once_with(101, 1, 50, operation_id="platega:test")
    awg.assert_awaited_once_with(101, 1, 30, operation_id="platega:test")
    finish_proxy.assert_awaited_once_with("platega:test")
    finish_awg.assert_awaited_once_with("platega:test")


@pytest.mark.asyncio
async def test_confirmed_platega_payment_with_ungranted_entitlement_does_not_claim_success(monkeypatch):
    import config

    tariff = subscription._tariff("pro")
    monkeypatch.setattr(config, "PLATEGA_MERCHANT_ID", "merchant")
    monkeypatch.setattr(config, "PLATEGA_SECRET", "secret")
    monkeypatch.setattr(subscription._pricing, "_record_purchase", AsyncMock(return_value=False))
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(side_effect=[
        {"entitlement_status": "needs_review", "reversed_at": None}, None,
    ]))
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._helpers, "notify_support_payment", AsyncMock(return_value=True))
    monkeypatch.setattr(subscription._platega, "_cancel_platega_expiry", lambda _: None)
    monkeypatch.setattr(subscription._platega, "get_transaction", AsyncMock(return_value=SimpleNamespace(
        transaction_id="tx-review", status="CONFIRMED",
        amount=Decimal(str(tariff["rubles"])), currency="RUB",
        commission=Decimal("0"), commission_type=0,
        payload=json.dumps({"tg_id": 101, "tariff_code": "pro"}),
    )))
    grants = AsyncMock()
    monkeypatch.setattr(subscription._platega.grants, "issue_paid_plans", grants)
    bot = SimpleNamespace(send_message=AsyncMock())

    response = await subscription.handle_platega_callback(FakeRequest({
        "id": "tx-review", "status": "CONFIRMED", "amount": tariff["rubles"],
        "currency": "RUB",
    }), bot)

    assert response.status == 200
    message = bot.send_message.await_args.args[1]
    assert "підтрим" in message or "поддерж" in message
    assert "активирована" not in message
    grants.assert_not_awaited()


@pytest.mark.asyncio
async def test_support_payment_summary_contains_identity_period_and_payment_details(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "SUPPORT_GROUP_ID", -100123)
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value=None))
    expiry = datetime(2026, 11, 18, 10, 0, 0)
    monkeypatch.setattr(subscription.Database, "get_user", AsyncMock(return_value={
        "subscription_expires_at": expiry,
    }))
    log_action = AsyncMock()
    monkeypatch.setattr(subscription.Database, "log_action", log_action)
    send = AsyncMock()
    bot = SimpleNamespace(send_message=send)
    purchase = {
        "base_code": "pro",
        "tariff": {
            "kind": None, "months": 6, "devices": 3, "awg_quota_gb": 30,
            "discount_percent": 10, "original_stars": 700,
        },
        "proxy_addon": {"gb": 100, "months": 3},
        "awg_addon": {"gb": 20, "months": 6},
    }

    await subscription._helpers.notify_support_payment(
        bot, event_key="stars:charge-1:SUCCESSFUL", tg_id=101,
        user=SimpleNamespace(first_name="<Anna>", last_name="Buyer", username="ann"),
        provider="Telegram Stars", status="Оплачен", amount=600,
        currency="XTR", transaction_id="charge-1", purchase=purchase,
        product_name="deytt./pro*", paid_at=datetime(2026, 10, 18, 10, 0, tzinfo=UTC),
    )

    text = send.await_args.args[1]
    assert send.await_args.args[0] == -100123
    assert "&lt;Anna&gt; Buyer (@ann)" in text
    assert "ID: <code>101</code>" in text
    assert "Срок тарифа: 6 мес." in text
    assert "Скидка: 10% (до скидки: 700 XTR)" in text
    assert "MTProxy: 100 ГБ, 3 мес." in text
    assert "Доп. AWG-трафик: 20 ГБ, 6 мес." in text
    assert "600 XTR" in text
    assert "18.10.2026 15:00:00 YEKT" in text
    assert "Доступ до: 18.11.2026 15:00:00 YEKT" in text
    assert "charge-1" in text
    log_action.assert_awaited_once_with(101, "payment_support_notified", "stars:charge-1:SUCCESSFUL")


@pytest.mark.asyncio
async def test_support_payment_summary_skips_previously_notified_event(monkeypatch):
    monkeypatch.setattr(subscription.Database, "fetchrow", AsyncMock(return_value={"1": 1}))
    send = AsyncMock()
    bot = SimpleNamespace(send_message=send)

    await subscription._helpers.notify_support_payment(
        bot, event_key="platega:tx-1:CONFIRMED", tg_id=101,
        provider="Platega", status="Оплачен", amount=149,
        currency="RUB", transaction_id="tx-1",
    )

    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_custom_selector_adjusts_both_dimensions_and_reaches_payment(monkeypatch):
    callback = FakeCallback("buy_manual")
    state = FakeState()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

    await subscription.start_custom_plan(callback, state)
    assert state.data == {"custom_devices": 1, "custom_months": 1, "custom_proxy_gb": 0}

    callback.data = "custom_adjust_devices_1"
    await subscription.adjust_custom_plan(callback, state)
    callback.data = "custom_adjust_months_1"
    await subscription.adjust_custom_plan(callback, state)
    assert state.data == {"custom_devices": 2, "custom_months": 2, "custom_proxy_gb": 0}

    callback.data = "custom_confirm"
    await subscription.choose_custom_plan(callback, state)
    assert state.data == {}
    markup = send.await_args.kwargs["reply_markup"]
    values = callback_values(markup)
    assert [c for c in values if c.startswith("pay_")] == [
        "pay_stars_custom_2_2", "pay_cards_custom_2_2",
    ]
    assert "px_custom_2_2_10" in values  # экран кастом-плана тоже с тумблером прокси
    text = send.await_args.args[2]
    assert "оплата тарифа deytt./custom" in text
    assert "📱 устройств: 2" in text
    assert "💰 сумма: 203 ₽" in text
    assert "прокси:" not in text  # по умолчанию аддон выключен

    callback.data = "px_custom_2_2_10"
    await subscription.pick_proxy_addon(callback)
    text = send.await_args.args[2]
    assert "🔌 mtproto: 10 ГБ на 2 мес. — +48 ₽" in text
    assert "💰 сумма: 251 ₽" in text
    assert text.index("📱 устройств: 2") < text.index("🔌 mtproto:") < text.index("💰 сумма: 251 ₽")


@pytest.mark.asyncio
async def test_upgrade_flow_adjusts_steps_and_confirm_generates_validated_payment_code(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback()

    state = FakeState({
        "upgrade_current": 3, "upgrade_extra": 0, "upgrade_months": 0,
        "upgrade_days": 20, "upgrade_expires_label": "01.11.2030",
    })
    callback.data = "custom_upgrade_devices_adjust_1"
    await subscription.adjust_custom_upgrade_devices(callback, state)
    assert int(state.data["upgrade_extra"]) == 1
    text = send.await_args.args[2]
    assert "устройств: 3 → <b>4</b>" in text
    assert "действует до: <b>01.11.2030</b> · срок не меняется" in text
    assert "продление: <b>+0 мес.</b>" in text
    assert "нажимайте «+»" in text
    assert send.await_args.kwargs["reply_markup"].inline_keyboard[0][1].text == "📱 +1 устр."
    assert "<b>доплата:" in text

    for _ in range(6):
        callback.data = "custom_upgrade_months_adjust_1"
        await subscription.adjust_custom_upgrade_months(callback, state)
    assert int(state.data["upgrade_months"]) == 6
    text = send.await_args.args[2]
    assert "продление: <b>+6 мес.</b>" in text
    assert "срок не меняется" not in text

    callback.data = "custom_upgrade_confirm"
    await subscription.confirm_custom_upgrade(callback, state)
    markup = send.await_args.kwargs["reply_markup"]
    values = callback_values(markup)
    assert [c for c in values if c.startswith("pay_")] == [
        "pay_stars_custom_upgrade_3_4_20_6", "pay_cards_custom_upgrade_3_4_20_6",
    ]


@pytest.mark.asyncio
async def test_upgrade_constructor_can_render_no_change_selection(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback()
    state = FakeState({
        "upgrade_current": 3, "upgrade_extra": 1, "upgrade_months": 0,
        "upgrade_days": 20, "upgrade_expires_label": "01.11.2030",
    })

    callback.data = "custom_upgrade_devices_adjust_-1"
    await subscription.adjust_custom_upgrade_devices(callback, state)

    assert int(state.data["upgrade_extra"]) == 0
    assert "deytt./plus" in send.await_args.args[2]


@pytest.mark.asyncio
async def test_upgrade_steps_clamp_to_contract_boundaries(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback()

    state = FakeState({
        "upgrade_current": 9, "upgrade_extra": 1, "upgrade_months": 0,
        "upgrade_days": 20, "upgrade_expires_label": "01.11.2030",
    })
    for _ in range(3):
        callback.data = "custom_upgrade_devices_adjust_1"
        await subscription.adjust_custom_upgrade_devices(callback, state)
    assert int(state.data["upgrade_extra"]) >= 1
    assert 9 + int(state.data["upgrade_extra"]) <= CUSTOM_MAX_DEVICES


@pytest.mark.asyncio
async def test_custom_proxy_only_selector_has_volume_term_and_payment(monkeypatch):
    callback = FakeCallback("custom_proxy_only")
    state = FakeState()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

    await subscription.start_custom_proxy_only(callback, state)
    assert state.data == {"custom_proxy_gb": 10, "custom_proxy_months": 1}
    values = callback_values(send.await_args.kwargs["reply_markup"])
    assert "custom_proxy_adjust_gb_1" in values
    assert "custom_proxy_adjust_months_1" in values

    callback.data = "custom_proxy_adjust_gb_1"
    await subscription.adjust_custom_proxy_only(callback, state)
    callback.data = "custom_proxy_adjust_months_1"
    await subscription.adjust_custom_proxy_only(callback, state)
    assert state.data == {"custom_proxy_gb": 20, "custom_proxy_months": 2}

    callback.data = "custom_proxy_confirm"
    await subscription.confirm_custom_proxy_only(callback, state)
    assert state.data == {}
    values = callback_values(send.await_args.kwargs["reply_markup"])
    assert values[:2] == [
        "pay_stars_proxy_only-px20x2", "pay_cards_proxy_only-px20x2",
    ]
    text = send.await_args.args[2]
    assert "оплата тарифа deytt./mt" in text
    assert "20 ГБ на 2 мес. — +96 ₽" in text
    assert "устройств" not in text


@pytest.mark.asyncio
async def test_custom_zero_devices_with_proxy_is_proxy_only(monkeypatch):
    callback = FakeCallback("buy_manual")
    state = FakeState()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)

    await subscription.start_custom_plan(callback, state)
    callback.data = "custom_adjust_devices_-1"
    await subscription.adjust_custom_plan(callback, state)
    callback.data = "custom_adjust_proxy_1"
    await subscription.adjust_custom_plan(callback, state)
    assert state.data == {"custom_devices": 0, "custom_months": 1, "custom_proxy_gb": 10}

    callback.data = "custom_confirm"
    await subscription.choose_custom_plan(callback, state)
    values = callback_values(send.await_args.kwargs["reply_markup"])
    assert values[:2] == [
        "pay_stars_custom_0_1-px10x1", "pay_cards_custom_0_1-px10x1",
    ]
    text = send.await_args.args[2]
    assert "оплата тарифа deytt./mt" in text
    assert "10 ГБ на 1 мес. — +24 ₽" in text
    assert "устройств" not in text


@pytest.mark.asyncio
async def test_upgrade_selectors_clamp_and_generate_server_validated_codes(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback()

    # Код апгрейда повторно проверяется при оплате.
    state = FakeState({
        "upgrade_current": 29, "upgrade_extra": 1, "upgrade_months": 0,
        "upgrade_days": 30, "upgrade_expires_label": "01.11.2030",
    })
    callback.data = "custom_upgrade_devices_adjust_1"
    await subscription.adjust_custom_upgrade_devices(callback, state)
    assert int(state.data["upgrade_extra"]) == 1
    callback.data = "custom_upgrade_confirm"
    await subscription.confirm_custom_upgrade(callback, state)
    assert callback_values(send.await_args.kwargs["reply_markup"])[0] == (
        "pay_stars_custom_upgrade_29_30_30_0"
    )

    # Только месяцы: 6 — потолок срока, устройства не меняются.
    state = FakeState({
        "upgrade_current": 5, "upgrade_extra": 0, "upgrade_months": 5,
        "upgrade_days": 20, "upgrade_expires_label": "01.11.2030",
    })
    callback.data = "custom_upgrade_months_adjust_1"
    await subscription.adjust_custom_upgrade_months(callback, state)
    assert int(state.data["upgrade_months"]) == 6
    callback.data = "custom_upgrade_confirm"
    await subscription.confirm_custom_upgrade(callback, state)
    assert callback_values(send.await_args.kwargs["reply_markup"])[0] == (
        "pay_stars_custom_upgrade_5_5_20_6"
    )


@pytest.mark.asyncio
async def test_payment_method_and_invoice_use_the_same_tariff_snapshot(monkeypatch):
    callback = FakeCallback("buy_pro")
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    create_quote = AsyncMock(return_value="quote-id-1234567890123456")
    monkeypatch.setattr(subscription.Database, "create_checkout_quote", create_quote)

    await subscription.choose_payment_method(callback)
    assert "179 ₽" in send.await_args.args[2]
    values = callback_values(send.await_args.kwargs["reply_markup"])
    assert [c for c in values if c.startswith("pay_")] == ["pay_stars_pro", "pay_cards_pro"]
    assert values[:1] == ["px_pro_10"]  # выключенный тумблер прокси — одна кнопка

    invoice = SimpleNamespace(message_id=77)
    callback.data = "pay_stars_pro"
    callback.bot = SimpleNamespace(send_invoice=AsyncMock(return_value=invoice), delete_message=AsyncMock())
    subscription._pending_invoices.clear()
    await subscription.create_invoice(callback)
    kwargs = callback.bot.send_invoice.await_args.kwargs
    assert kwargs["currency"] == "XTR"
    assert kwargs["payload"] == f"{subscription.PAYLOAD_PREFIX}q:quote-id-1234567890123456"
    assert kwargs["prices"][0].amount == TARIFFS["pro"]["stars"]
    create_quote.assert_awaited_once_with(101, "pro", pricing_module.resolve_purchase("pro"), "stars")
    assert subscription._pending_invoices[101] == 77


class DummyTask:
    def __init__(self):
        self.cancelled = False

    def done(self):
        return False

    def cancel(self):
        self.cancelled = True


@pytest.mark.asyncio
async def test_card_checkout_creates_direct_link_and_schedules_expiry(monkeypatch):
    callback = FakeCallback("pay_cards_pro")
    payment = SimpleNamespace(
        transaction_id="tx-pro", redirect_url="https://pay.example/tx-pro",
    )
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    quote = AsyncMock(return_value="card-quote-123456789012")
    monkeypatch.setattr(subscription.Database, "create_checkout_quote", quote)
    monkeypatch.setattr(subscription._platega, "create_payment", AsyncMock(return_value=payment))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    task = DummyTask()

    def create_task(coro):
        coro.close()
        return task

    monkeypatch.setattr(subscription.asyncio, "create_task", create_task)
    subscription._platega_expiry_tasks.clear()

    await subscription.create_platega_payment(callback)

    assert subscription._platega.create_payment.await_args.kwargs["quote_id"] == "card-quote-123456789012"
    quote.assert_awaited_once_with(101, "pro", pricing_module.resolve_purchase("pro"), "platega")
    markup = send.await_args.kwargs["reply_markup"]
    assert markup.inline_keyboard[0][0].url == "https://pay.example/tx-pro"
    assert send.await_args.kwargs["banner_name"] == "payment_created"
    assert subscription._platega_expiry_tasks == {"tx-pro": task}


@pytest.mark.asyncio
async def test_card_checkout_failure_does_not_show_or_schedule_a_link(monkeypatch):
    callback = FakeCallback("pay_cards_pro")
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(
        subscription.Database, "create_checkout_quote",
        AsyncMock(return_value="card-quote-123456789012"),
    )
    monkeypatch.setattr(
        subscription._platega, "create_payment",
        AsyncMock(side_effect=subscription.PlategaError("provider unavailable")),
    )
    send = AsyncMock()
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    subscription._platega_expiry_tasks.clear()

    await subscription.create_platega_payment(callback)

    assert callback.answers[-1][1]["show_alert"] is True
    send.assert_not_awaited()
    assert subscription._platega_expiry_tasks == {}


@pytest.mark.asyncio
async def test_expired_external_link_notifies_only_while_unconfirmed(monkeypatch):
    monkeypatch.setattr(subscription.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    bot = SimpleNamespace(send_message=AsyncMock())
    current = object()
    monkeypatch.setattr(subscription.asyncio, "current_task", lambda: current)
    subscription._platega_expiry_tasks["tx"] = current

    monkeypatch.setattr(subscription._platega, "get_payment_status", AsyncMock(return_value="PENDING"))
    await subscription._notify_platega_expired(bot, 101, "tx")
    bot.send_message.assert_awaited_once()
    assert "tx" not in subscription._platega_expiry_tasks

    bot.send_message.reset_mock()
    monkeypatch.setattr(subscription._platega, "get_payment_status", AsyncMock(return_value="CONFIRMED"))
    await subscription._notify_platega_expired(bot, 101, "confirmed")
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_referral_and_promo_flows_escape_input_and_clear_state(monkeypatch):
    callback = FakeCallback("menu_referral")
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._referral, "create_start_link", AsyncMock(return_value="https://t.me/bot?start=a&b=<x>"))
    monkeypatch.setattr(subscription.Database, "count_referrals", AsyncMock(return_value=3))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    await subscription.show_referral(callback)
    assert "&amp;" in send.await_args.args[2] and "&lt;x&gt;" in send.await_args.args[2]

    state = FakeState({"waiting": True})
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=101, username="buyer", first_name="Buyer"),
        text="PROMO", delete=AsyncMock(),
        bot=SimpleNamespace(), chat=SimpleNamespace(id=101),
    )
    ensure = AsyncMock(return_value=False)
    monkeypatch.setattr(subscription.Database, "ensure_sales_user", ensure)
    monkeypatch.setattr(subscription.Database, "redeem_promo_code",
                        AsyncMock(return_value=(True, "promo_applied_months", 2)))
    promo_grant = AsyncMock()
    monkeypatch.setattr(subscription._promo.grants, "issue_promo_plans", promo_grant)
    await subscription.redeem_promo(message, state)
    promo_grant.assert_awaited_once()
    assert promo_grant.await_args.args[4] == 2  # план на наградной срок
    ensure.assert_awaited_once_with(101, "buyer", "Buyer")
    message.delete.assert_awaited_once()
    assert state.data == {}


@pytest.mark.asyncio
async def test_promo_command_opens_input_without_redeeming_it(monkeypatch):
    state = FakeState({"waiting": True})
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=101, username=None, first_name=None),
        text="/promo", bot=SimpleNamespace(),
        chat=SimpleNamespace(id=101),
    )
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    redeem = AsyncMock()
    ensure = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "ensure_sales_user", ensure)
    monkeypatch.setattr(subscription.Database, "redeem_promo_code", redeem)

    await subscription.show_promo_command(message, state)

    assert state.state == subscription.PromoStates.waiting_for_code
    ensure.assert_awaited_once_with(101, "user", "user")
    redeem.assert_not_awaited()
    assert send.await_args.args[2] == subscription.t("ru", "promo_prompt")


@pytest.mark.asyncio
async def test_promo_command_in_active_fsm_is_not_redeemed(monkeypatch):
    state = FakeState({"waiting": True})
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=101, username="buyer", first_name="Buyer"),
        text="/promo@deyttbot", delete=AsyncMock(),
        bot=SimpleNamespace(), chat=SimpleNamespace(id=101),
    )
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    redeem = AsyncMock()
    ensure = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "ensure_sales_user", ensure)
    monkeypatch.setattr(subscription.Database, "redeem_promo_code", redeem)

    await subscription.redeem_promo(message, state)

    assert state.state == subscription.PromoStates.waiting_for_code
    ensure.assert_awaited_once_with(101, "buyer", "Buyer")
    message.delete.assert_not_awaited()
    redeem.assert_not_awaited()
    assert send.await_args.args[2] == subscription.t("ru", "promo_prompt")


def test_unlimited_devices_flag_wins_over_tariff():
    user = {
        "access_type": "premium",
        "subscription_expires_at": utcnow() + timedelta(days=20),
        "subscription_tariff_code": "custom_2_1",
        "subscription_device_limit": 2,
        "subscription_unlimited_devices": True,
    }
    assert subscription._subscription_device_limit(user) is None


@pytest.mark.asyncio
async def test_addon_and_upgrade_purchases_validate_user_db_state(monkeypatch):
    # User without active subscription cannot buy custom_add_devices_* or custom_upgrade_*
    monkeypatch.setattr(
        subscription.Database, "get_user",
        AsyncMock(return_value={
            "access_type": "none",
            "subscription_expires_at": None,
            "subscription_tariff_code": None,
            "subscription_device_limit": None,
            "blocked_at": None,
        }),
    )
    assert await subscription._pricing.resolve_user_purchase("custom_add_devices_9_10_1", 101) is None
    assert await subscription._pricing.resolve_user_purchase("custom_upgrade_9_10_1_0", 101) is None

    # User with active 3-device subscription expiring in 20 days cannot spoof current=9 or days=1
    expiry = utcnow() + timedelta(days=20)
    monkeypatch.setattr(
        subscription.Database, "get_user",
        AsyncMock(return_value={
            "access_type": "premium",
            "subscription_expires_at": expiry,
            "subscription_tariff_code": "plus",
            "subscription_device_limit": 3,
            "blocked_at": None,
        }),
    )
    assert await subscription._pricing.resolve_user_purchase("custom_add_devices_9_10_20", 101) is None
    assert await subscription._pricing.resolve_user_purchase("custom_add_devices_3_10_1", 101) is None
    assert await subscription._pricing.resolve_user_purchase("custom_upgrade_9_10_20_0", 101) is None
    assert await subscription._pricing.resolve_user_purchase("custom_upgrade_3_10_1_0", 101) is None
    # Matching current=3 and days=20 succeeds
    valid_add = await subscription._pricing.resolve_user_purchase("custom_add_devices_3_5_20", 101)
    assert valid_add is not None and valid_add["tariff"]["device_limit"] == 5
    valid_upg = await subscription._pricing.resolve_user_purchase("custom_upgrade_3_5_20_1", 101)
    assert valid_upg is not None and valid_upg["tariff"]["device_limit"] == 5



@pytest.mark.asyncio
@pytest.mark.parametrize("kind,months,expected", [
    ("time", 1, 1), ("upgrade", 3, 3), ("upgrade", 0, None),
    ("devices", 0, None), ("proxy_only", 1, None), (None, 1, 1),
])
async def test_awg_paid_months_match_outbox_and_delivery(monkeypatch, kind, months, expected):
    grants = subscription._platega.grants
    tariff = {"kind": kind, "months": months, "devices": 5, "device_limit": 5}
    record = AsyncMock()
    code = "custom_upgrade_3_5_4_3" if kind == "upgrade" else "test"
    await pricing_module._record_purchase(record, 101, "tx", code, 100, tariff, operation_id="tx")
    assert record.await_args.kwargs["grant_awg_months"] == expected
    issue = AsyncMock(return_value={})
    monkeypatch.setattr(grants.admin_client, "issue_awg_plan", issue)
    monkeypatch.setattr(grants, "_enqueue_awg_grant", AsyncMock())
    monkeypatch.setattr(grants, "_finish_awg_grant", AsyncMock())
    await grants.issue_paid_plans(None, 101, 101, "ru", {"tariff": tariff, "proxy_addon": None}, "tx")
    if expected:
        issue.assert_awaited_once_with(101, expected, 30, operation_id="tx")
    else:
        issue.assert_not_awaited()
