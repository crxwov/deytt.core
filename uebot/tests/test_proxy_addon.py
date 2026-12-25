# -*- coding: utf-8 -*-
"""Прокси-аддон: грамматика кода, пикер на экране оплаты, суммы в счёте,
выдача планов после оплаты и экран «Мой трафик»."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from config import TARIFFS
from handlers import menu, subscription
from handlers._subscription import grants, pricing
from tariff_catalog import (
    AWG_BASE_GB,
    AWG_ADDON_RUB_PER_STEP,
    PROXY_ADDON_GB_MAX,
    PROXY_ADDON_GB_MIN,
    PROXY_ADDON_GB_STEP,
    PROXY_ADDON_RUB_PER_STEP,
    awg_addon_quote,
    encode_awg_addon,
    encode_proxy_addon,
    proxy_addon_quote,
    split_proxy_addon,
)
from utils import admin_client


class FakeCallback:
    def __init__(self, data="buy_pro", tg_id=101, chat_id=101):
        self.data = data
        self.from_user = SimpleNamespace(id=tg_id)
        self.message = SimpleNamespace(chat=SimpleNamespace(id=chat_id))
        self.bot = SimpleNamespace()
        self.answers = []

    async def answer(self, *args, **kwargs):
        self.answers.append((args, kwargs))


def callback_values(markup):
    return [button.callback_data for row in markup.inline_keyboard for button in row]


# ── чистая грамматика и цены ──────────────────────────────────────────────

def test_addon_grammar_roundtrip_and_validation():
    assert split_proxy_addon("pro") == ("pro", None)
    code = "pro" + encode_proxy_addon(100, 1)
    base, addon = split_proxy_addon(code)
    assert base == "pro" and addon["gb"] == 100 and addon["months"] == 1
    with pytest.raises(ValueError):
        split_proxy_addon("pro-px15x1")   # не кратен шагу 10 ГБ
    with pytest.raises(ValueError):
        split_proxy_addon("pro-px210x1")  # выше потолка 200 ГБ
    with pytest.raises(ValueError):
        split_proxy_addon("pro-px100x0")  # нулевой срок запрещён
    for gb in range(PROXY_ADDON_GB_MIN, PROXY_ADDON_GB_MAX + 1, PROXY_ADDON_GB_STEP):
        quote = proxy_addon_quote(gb, 3)
        assert quote["rubles"] == gb // PROXY_ADDON_GB_STEP * PROXY_ADDON_RUB_PER_STEP * 3
        assert quote["stars"] >= quote["rubles"]


def test_addon_price_is_linear_24_rub_per_10gb():
    assert proxy_addon_quote(10, 1)["rubles"] == 24
    assert proxy_addon_quote(50, 1)["rubles"] == 120
    assert proxy_addon_quote(100, 1)["rubles"] == 240
    assert proxy_addon_quote(100, 2)["rubles"] == 480  # срок аддона = срок подписки


def test_awg_quota_is_included_and_addon_is_server_validated():
    base = pricing.resolve_purchase("pro")
    assert base["tariff"]["awg_quota_gb"] == AWG_BASE_GB
    code = "pro" + encode_awg_addon(20, 1) + encode_proxy_addon(50, 1)
    purchase = pricing.resolve_purchase(code)
    assert purchase["base_code"] == "pro"
    assert purchase["tariff"]["awg_quota_gb"] == 50
    assert purchase["tariff"]["rubles"] == 179 + (20 * AWG_ADDON_RUB_PER_STEP // 10) + 120
    assert purchase["awg_addon"] == awg_addon_quote(20, 1)
    assert purchase["proxy_addon"]["gb"] == 50


def test_proxy_only_purchase_has_no_devices_and_keeps_proxy_quote():
    purchase = pricing.resolve_purchase("proxy_only-px50x3")
    assert purchase["base_code"] == "proxy_only"
    assert purchase["tariff"]["kind"] == "proxy_only"
    assert purchase["tariff"]["devices"] == 0
    assert purchase["tariff"]["months"] == 3
    assert purchase["tariff"]["rubles"] == 360
    assert purchase["proxy_addon"]["gb"] == 50
    assert pricing.resolve_purchase("proxy_only") is None
    assert pricing.resolve_purchase("proxy_only-px15x1") is None


def test_resolve_purchase_adds_prices_without_touching_subscription():
    pro = TARIFFS["pro"]
    purchase = pricing.resolve_purchase("pro" + encode_proxy_addon(50, 1))
    assert purchase["base_code"] == "pro"
    assert purchase["tariff"]["stars"] == pro["stars"] + proxy_addon_quote(50, 1)["stars"]
    assert purchase["tariff"]["months"] == pro["months"]
    assert purchase["tariff"]["devices"] == pro["devices"]
    # докупка устройств с хвостом аддона — невалидная склейка
    assert pricing.resolve_purchase("custom_add_devices_9_10_30-px50x1") is None
    assert pricing.resolve_purchase("nosuch-px50x1") is None


# ── экран оплаты: пикер ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_payment_screen_offers_gb_picker(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback("buy_pro")

    await subscription.choose_payment_method(callback)

    values = callback_values(send.await_args.kwargs["reply_markup"])
    assert values[:1] == ["px_pro_10"]  # выключенный тумблер — одна кнопка
    assert [c for c in values if c.startswith("pay_")] == ["pay_stars_pro", "pay_cards_pro"]
    texts = [b.text for row in send.await_args.kwargs["reply_markup"].inline_keyboard for b in row]
    assert "🔌 mtproto: нет" in texts
    assert "🔌 mtproto: да" not in texts  # степпер появляется только после включения


@pytest.mark.asyncio
async def test_picker_switches_payment_codes_and_total(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback("px_pro_10")

    await subscription.pick_proxy_addon(callback)

    text = send.await_args.args[2]
    assert text.count("203 ₽") == 1  # 179 + 24
    assert "🔌 mtproto: 10 ГБ на 1 мес. — +24 ₽" in text
    assert "оплата тарифа deytt./pro*" in text
    assert text.index("📱 устройств: 5") < text.index("🔌 mtproto:") < text.index("💰 сумма: 203 ₽")
    markup = send.await_args.kwargs["reply_markup"]
    values = callback_values(markup)
    assert "pay_stars_pro-px10x1" in values and "px_pro-px10x1_0" in values
    texts = [b.text for row in markup.inline_keyboard for b in row]
    assert "🔌 mtproto: да" in texts and "🔌 10 ГБ" in texts

    # шаг +10 ГБ — +24 ₽
    callback.data = "px_pro_100"
    await subscription.pick_proxy_addon(callback)
    assert send.await_args.args[2].count("419 ₽") == 1  # 179 + 240
    assert "pay_stars_pro-px100x1" in callback_values(send.await_args.kwargs["reply_markup"])

    # снятие выбора возвращает чистые коды
    callback.data = "px_pro_0"
    await subscription.pick_proxy_addon(callback)
    assert [c for c in callback_values(send.await_args.kwargs["reply_markup"])
            if c.startswith("pay_")] == ["pay_stars_pro", "pay_cards_pro"]


@pytest.mark.asyncio
async def test_awg_picker_changes_quota_and_payment_code(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback("buy_pro")

    await subscription.choose_payment_method(callback)
    values = callback_values(send.await_args.kwargs["reply_markup"])
    assert "awg_pro_10" in values
    assert "🛡 AmneziaWG: 30 ГБ включено" in [
        b.text for row in send.await_args.kwargs["reply_markup"].inline_keyboard for b in row
    ] or "30 ГБ включено" in send.await_args.args[2]

    callback.data = "awg_pro_10"
    await subscription.pick_awg_addon(callback)
    text = send.await_args.args[2]
    assert "🛡 amneziawg: 40 ГБ на 1 мес. — +24 ₽" in text
    assert "💰 сумма: 203 ₽" in text
    assert "pay_stars_pro-awg10x1" in callback_values(send.await_args.kwargs["reply_markup"])


@pytest.mark.asyncio
async def test_picker_rejects_unknown_bucket(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", send)
    callback = FakeCallback("px_pro_999")

    await subscription.pick_proxy_addon(callback)

    send.assert_not_awaited()
    assert callback.answers[0]  # alert об недоступности


# ── invoice: звёзды включают аддон ───────────────────────────────────────

@pytest.mark.asyncio
async def test_stars_invoice_total_includes_addon(monkeypatch):
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    invoice = SimpleNamespace(message_id=7)
    callback = FakeCallback("pay_stars_pro-px100x1")
    callback.bot = SimpleNamespace(send_invoice=AsyncMock(return_value=invoice))
    quote = AsyncMock(return_value="quote-addon-123456789012")
    monkeypatch.setattr(subscription.Database, "create_checkout_quote", quote)

    await subscription.create_invoice(callback)

    kwargs = callback.bot.send_invoice.await_args.kwargs
    assert kwargs["payload"] == f"{subscription.PAYLOAD_PREFIX}q:quote-addon-123456789012"
    assert kwargs["prices"][0].amount == TARIFFS["pro"]["stars"] + proxy_addon_quote(100, 1)["stars"]
    quote.assert_awaited_once_with(
        101, "pro-px100x1", pricing.resolve_purchase("pro-px100x1"), "stars",
    )


@pytest.mark.asyncio
async def test_checkout_rejects_tampered_total(monkeypatch):
    query = SimpleNamespace(
        invoice_payload=f"{subscription.PAYLOAD_PREFIX}pro-px100x1",
        currency="XTR", total_amount=TARIFFS["pro"]["stars"],  # база без аддона
        answer=AsyncMock(),
    )

    await subscription.approve_checkout(query)

    assert query.answer.await_args.kwargs["ok"] is False


@pytest.mark.asyncio
async def test_success_records_base_code_and_grants_addon(monkeypatch):
    purchase = pricing.resolve_purchase("pro-px100x1")
    tariff = purchase["tariff"]
    quote_id = "proxy-addon-quote-1234"
    monkeypatch.setattr(subscription.Database, "get_checkout_quote", AsyncMock(return_value={
        "purchase_code": "pro-px100x1", "purchase": purchase,
    }))
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(subscription.Database, "record_paid_subscription", record)
    monkeypatch.setattr(subscription.Database, "log_action", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "cleanup_pending_invoice", AsyncMock())
    monkeypatch.setattr(subscription._helpers, "_language", AsyncMock(return_value="ru"))
    monkeypatch.setattr(subscription.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    grants_mock = AsyncMock()
    monkeypatch.setattr(subscription._stars.grants, "issue_paid_plans", grants_mock)
    message = SimpleNamespace(
        successful_payment=SimpleNamespace(
            invoice_payload=f"{subscription.PAYLOAD_PREFIX}q:{quote_id}",
            currency="XTR", total_amount=tariff["stars"],
            telegram_payment_charge_id="ch-1",
        ),
        from_user=SimpleNamespace(id=101), bot=SimpleNamespace(),
        chat=SimpleNamespace(id=101),
    )

    await subscription.accept_successful_payment(message)

    assert record.await_args.args[2] == "pro"       # в подписку — чистая база
    assert record.await_args.args[3] == tariff["stars"]  # списанная сумма полная
    purchase = grants_mock.await_args.args[4]
    assert purchase["proxy_addon"] == proxy_addon_quote(100, 1)


# ── grants: вызовы панели и тексты ───────────────────────────────────────

async def _issue_all(bot, purchase):
    await grants.issue_paid_plans(bot, 101, 101, "ru", purchase)


@pytest.mark.asyncio
async def test_proxy_only_grant_skips_awg(monkeypatch):
    proxy = AsyncMock(return_value={"issued": {
        "extended": False, "quota_bytes": 50 * 2**30,
        "expires_at": "2026-12-14 12:00:00", "keys": [],
    }})
    awg = AsyncMock()
    monkeypatch.setattr(admin_client, "issue_proxy_plan", proxy)
    monkeypatch.setattr(admin_client, "issue_awg_plan", awg)
    bot = SimpleNamespace(send_message=AsyncMock())

    await _issue_all(bot, pricing.resolve_purchase("proxy_only-px50x3"))

    proxy.assert_awaited_once_with(101, 3, 50)
    awg.assert_not_awaited()
    assert any("лимит mtproto продлён" in call.args[1] for call in bot.send_message.await_args_list)


@pytest.mark.asyncio
async def test_grants_issues_both_quotas_and_sends_links(monkeypatch):
    proxy_plan = {"issued": {
        "extended": False, "quota_bytes": 200 * 2**30, "expires_at": "2026-10-14 12:00:00",
        "keys": [{"endpoint": "multi.deytt.space", "port": 2053,
                  "link": "tg://proxy?server=multi.deytt.space&port=2053&secret=ee1"},
                 {"endpoint": "de.deytt.space", "port": 2053, "link": "tg://proxy?x=1"}],
    }}
    awg_plan = {"plan": {
        "extended": False, "quota_bytes": 100 * 2**30, "expires_at": "2026-10-14 12:00:00",
        "key": {"name": "awg_101_ab", "vpn_key": "amnezia://host?p=1&k=2"},
    }}
    proxy = AsyncMock(return_value=proxy_plan)
    awg = AsyncMock(return_value=awg_plan)
    monkeypatch.setattr(admin_client, "issue_proxy_plan", proxy)
    monkeypatch.setattr(admin_client, "issue_awg_plan", awg)
    bot = SimpleNamespace(send_message=AsyncMock())
    purchase = pricing.resolve_purchase("pro-px200x1")

    await _issue_all(bot, purchase)

    proxy.assert_awaited_once_with(101, 1, 200)
    awg.assert_awaited_once_with(101, 1, 30)
    texts = [c.args[1] for c in bot.send_message.await_args_list]
    assert any("multi.deytt.space:2053" in text and "&amp;" in text for text in texts)
    assert any("ключ amneziawg создан" in text and "amnezia://host?p=1&amp;k=2" in text
               for text in texts)
    assert all("не удалось" not in text for text in texts)


@pytest.mark.asyncio
async def test_grants_renewal_is_brief_and_awg_only_without_addon(monkeypatch):
    awg = AsyncMock(return_value={"plan": {
        "extended": True, "quota_bytes": 100 * 2**30,
        "expires_at": "2026-12-14 12:00:00", "key": None,
    }})
    proxy = AsyncMock()
    monkeypatch.setattr(admin_client, "issue_proxy_plan", proxy)
    monkeypatch.setattr(admin_client, "issue_awg_plan", awg)
    bot = SimpleNamespace(send_message=AsyncMock())

    await _issue_all(bot, pricing.resolve_purchase("start"))

    proxy.assert_not_awaited()
    awg.assert_awaited_once_with(101, 1, 30)
    text = bot.send_message.await_args.args[1]
    assert "продлён" in text and "добавить" not in text


@pytest.mark.asyncio
async def test_grants_failure_never_escapes_and_hints_support(monkeypatch):
    async def boom(*args, **kwargs):
        raise admin_client.AdminPanelError("панель недоступна")
    monkeypatch.setattr(admin_client, "issue_proxy_plan", boom)
    monkeypatch.setattr(admin_client, "issue_awg_plan", boom)
    bot = SimpleNamespace(send_message=AsyncMock())

    await _issue_all(bot, pricing.resolve_purchase("pro-px100x1"))

    hint = bot.send_message.await_args.args[1]
    assert "поддержку" in hint and "оплата зачислена" in hint


@pytest.mark.asyncio
async def test_device_purchase_skips_awg_and_proxy(monkeypatch):
    proxy = AsyncMock()
    awg = AsyncMock()
    monkeypatch.setattr(admin_client, "issue_proxy_plan", proxy)
    monkeypatch.setattr(admin_client, "issue_awg_plan", awg)
    bot = SimpleNamespace(send_message=AsyncMock())
    purchase = pricing.resolve_purchase("custom_add_devices_3_5_21")

    await _issue_all(bot, purchase)

    proxy.assert_not_awaited()
    awg.assert_not_awaited()
    bot.send_message.assert_not_awaited()


# ── «Мой трафик» ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_traffic_screen_renders_both_sections(monkeypatch):
    summary = {
        "ok": True,
        "proxy": {"quota_bytes": 200 * 2**30, "used_bytes": 50 * 2**30, "days_left": 25,
                  "keys": [{"server_name": "nl", "used_bytes": 40 * 2**30, "curr_connects": 2,
                              "link": "tg://proxy?server=nl&port=2053&secret=ee1"},
                           {"server_name": "FI", "used_bytes": 10 * 2**30, "curr_connects": 0,
                              "link": "tg://proxy?server=fi&port=2053&secret=ee2"}]},
        "awg": None,
    }
    monkeypatch.setattr(admin_client, "traffic_summary", AsyncMock(return_value=summary))
    monkeypatch.setattr(menu._common, "_get_user_lang", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu.MessageManager, "send_or_edit", send)

    await menu.show_traffic(FakeCallback("menu_traffic"))

    text = send.await_args.args[2]
    assert send.await_args.kwargs["banner_name"] == "traffic"
    assert "мой трафик" in text and "50 / 200" in text and "25 дн." in text
    assert "▰" in text and "сесс" not in text
    assert "• <a href=\"tg://proxy?server=nl&amp;port=2053&amp;secret=ee1\">Нидерланды</a> · 40 ГБ" in text
    assert "amneziawg — квота не подключена" in text


@pytest.mark.asyncio
async def test_traffic_screen_panel_outage_is_graceful(monkeypatch):
    async def down(tg_id):
        raise admin_client.AdminPanelError("панель не ответила")
    monkeypatch.setattr(admin_client, "traffic_summary", down)
    monkeypatch.setattr(menu._common, "_get_user_lang", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu.MessageManager, "send_or_edit", send)

    await menu.show_traffic(FakeCallback("menu_traffic"))

    assert "временно недоступны" in send.await_args.args[2]


# ── admin_client: гейтки и разбор ответов ────────────────────────────────

@pytest.mark.asyncio
async def test_admin_client_requires_configured_token(monkeypatch):
    monkeypatch.setattr(admin_client, "MINIAPP_INTERNAL_TOKEN", "")
    with pytest.raises(admin_client.AdminPanelError):
        await admin_client.traffic_summary(101)


# ── промо-активация даёт прокси «сам по себе» ─────────────────────────────

@pytest.mark.asyncio
async def test_issue_promo_plans_uses_panel_default_quota(monkeypatch):
    plan = {"issued": {"extended": False, "plan_id": 9, "quota_bytes": 100 * 2**30,
                       "expires_at": "2026-10-14 12:00:00",
                       "keys": [{"endpoint": "de.deytt.space", "port": 2053,
                                 "link": "tg://proxy?x=1"}]}}
    proxy = AsyncMock(return_value=plan)
    monkeypatch.setattr(admin_client, "issue_proxy_plan", proxy)
    bot = SimpleNamespace(send_message=AsyncMock())

    await grants.issue_promo_plans(bot, 101, 101, "ru", 2)

    # без gb → панель берёт MTPROXY_PLAN_DEFAULT_GB; note промо — различаем источник
    proxy.assert_awaited_once_with(101, 2, note="promo", days=None, unlimited_traffic=False)
    text = bot.send_message.await_args.args[1]
    assert "de.deytt.space:2053" in text and "100" in text


def test_traffic_moved_from_main_menu_into_keys():
    from keyboards import main_menu_kb, keys_created_kb, keys_empty_kb
    main = callback_values(main_menu_kb("ru", has_subscription=True))
    assert "menu_traffic" not in main          # из главного меню убрано
    assert "menu_traffic" in callback_values(keys_created_kb(lang="ru"))
    assert "menu_traffic" in callback_values(keys_empty_kb("ru"))  # план есть даже до генерации ключей


def test_promo_reward_maps_to_grant_months():
    from _database.promos import PROMO_PROXY_MAX_MONTHS, PromosMixin  # noqa: F401
    # 365 дней ~ 13 месяцев, но не больше потолка панели
    assert max(1, -(-365 // 30)) == 13 <= PROMO_PROXY_MAX_MONTHS
    assert PROMO_PROXY_MAX_MONTHS == 36


# ── раздел «Прокси» в «Ключах» ────────────────────────────────────────────

def _proxy_deps():
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock as AM
    return NS(
        _get_user_lang=AM(return_value="ru"),
        _require_active_subscription=AM(return_value=True),
        MessageManager=NS(send_or_edit=AM()),
    )


_PLAN_SUMMARY = {"ok": True, "proxy": {
    "quota_bytes": 100 * 2**30, "used_bytes": 12 * 2**30, "days_left": 27,
    "keys": [
        {"server_name": "nl", "used_bytes": 10 * 2**30, "curr_connects": 1,
         "link": "tg://proxy?server=nl&port=2053&secret=ee1"},
        {"server_name": "DE", "used_bytes": 2 * 2**30, "curr_connects": 0,
         "link": "tg://proxy?server=de&port=2053&secret=ee2"},
    ],
}, "awg": None}


@pytest.mark.asyncio
async def test_proxy_section_renders_plan_with_links(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb
    monkeypatch.setattr(proxy_cb.admin_client, "traffic_summary",
                        AsyncMock(return_value=_PLAN_SUMMARY))
    deps = _proxy_deps()
    await proxy_cb.manage_proxy(FakeCallback(data="keys_manage_proxy"), deps=deps)
    send = deps.MessageManager.send_or_edit
    text = send.await_args.args[2]
    assert send.await_args.kwargs["banner_name"] == "mtproto"
    assert "📡 mtproto для Telegram" in text and "12" in text and "27" in text
    assert "добавить Нидерланды" in text and "server=nl&amp;port=2053" in text
    kb = send.await_args.kwargs["reply_markup"]
    assert callback_values(kb) == ["keys_manage_proxy", "back_keys"]  # «обновить»+назад


@pytest.mark.asyncio
async def test_proxy_section_offers_get_when_no_plan(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb
    monkeypatch.setattr(proxy_cb.admin_client, "traffic_summary",
                        AsyncMock(return_value={"ok": True, "proxy": None, "awg": None}))
    deps = _proxy_deps()
    await proxy_cb.manage_proxy(FakeCallback(data="keys_manage_proxy"), deps=deps)
    send = deps.MessageManager.send_or_edit
    assert "ещё не подключён" in send.await_args.args[2]
    assert send.await_args.kwargs["banner_name"] == "mtproto"
    assert callback_values(send.await_args.kwargs["reply_markup"]) == ["keys_proxy_grant", "back_keys"]


@pytest.mark.asyncio
async def test_proxy_grant_issues_default_plan_and_rerenders(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb
    issue = AsyncMock(return_value={"ok": True, "issued": {"plan_id": 5, "keys": []}})
    monkeypatch.setattr(proxy_cb.admin_client, "issue_proxy_plan", issue)
    monkeypatch.setattr(proxy_cb.admin_client, "traffic_summary",
                        AsyncMock(return_value=_PLAN_SUMMARY))
    deps = _proxy_deps()
    await proxy_cb.grant_proxy(FakeCallback(data="keys_proxy_grant"), deps=deps)
    issue.assert_awaited_once_with(101, 1, note="self")  # дефолтная квота панели, 1 мес.
    text = deps.MessageManager.send_or_edit.await_args.args[2]
    assert deps.MessageManager.send_or_edit.await_args.kwargs["banner_name"] == "mtproto"
    assert "добавить Нидерланды" in text  # после выдачи — сразу экран с планом


@pytest.mark.asyncio
async def test_proxy_grant_failure_shows_support_hint(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb

    async def boom(*args, **kwargs):
        raise proxy_cb.admin_client.AdminPanelError("панель легла")

    monkeypatch.setattr(proxy_cb.admin_client, "issue_proxy_plan", boom)
    deps = _proxy_deps()
    await proxy_cb.grant_proxy(FakeCallback(data="keys_proxy_grant"), deps=deps)
    text = deps.MessageManager.send_or_edit.await_args.args[2]
    assert "поддержк" in text.lower() or "support" in text.lower()


def test_keys_kb_contains_proxy_entry():
    from keyboards import keys_created_kb, keys_empty_kb
    assert "keys_manage_proxy" in callback_values(keys_created_kb(lang="ru"))
    assert "keys_manage_proxy" in callback_values(keys_empty_kb("ru"))


@pytest.mark.asyncio
async def test_proxy_grant_already_claimed_renders_plan_gracefully(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb

    async def already_claimed(*args, **kwargs):
        raise proxy_cb.admin_client.AdminPanelError("бесплатная выдача прокси уже использована")

    monkeypatch.setattr(proxy_cb.admin_client, "issue_proxy_plan", already_claimed)
    monkeypatch.setattr(proxy_cb.admin_client, "traffic_summary",
                        AsyncMock(return_value=_PLAN_SUMMARY))
    deps = _proxy_deps()
    await proxy_cb.grant_proxy(FakeCallback(data="keys_proxy_grant"), deps=deps)
    text = deps.MessageManager.send_or_edit.await_args.args[2]
    assert deps.MessageManager.send_or_edit.await_args.kwargs["banner_name"] == "mtproto"
    assert ("добавить Нидерланды" in text or "server=nl" in text)  # вместо ошибки красиво отрендерил активный план


@pytest.mark.asyncio
async def test_proxy_grant_allows_trial_user(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb
    issue = AsyncMock(return_value={"ok": True, "issued": {"plan_id": 5, "keys": []}})
    monkeypatch.setattr(proxy_cb.admin_client, "issue_proxy_plan", issue)
    monkeypatch.setattr(proxy_cb.admin_client, "traffic_summary",
                        AsyncMock(return_value=_PLAN_SUMMARY))
    deps = _proxy_deps()
    deps.Database = AsyncMock()
    deps.Database._pool = True
    deps.Database.get_user = AsyncMock(return_value={"access_type": "trial", "blocked_at": None})
    await proxy_cb.grant_proxy(FakeCallback(data="keys_proxy_grant"), deps=deps)
    issue.assert_awaited_once_with(101, 1, note="self")


@pytest.mark.asyncio
async def test_manage_proxy_allows_proxy_only_without_active_vpn_sub(monkeypatch):
    from handlers._keys.callbacks import proxy as proxy_cb
    monkeypatch.setattr(proxy_cb.admin_client, "traffic_summary",
                        AsyncMock(return_value=_PLAN_SUMMARY))
    deps = _proxy_deps()
    deps.Database = AsyncMock()
    deps.Database.is_subscription_active = AsyncMock(return_value=False)
    deps._require_active_subscription = AsyncMock()

    await proxy_cb.manage_proxy(FakeCallback(data="keys_manage_proxy"), deps=deps)
    # _require_active_subscription не должен быть вызван, так как найден активный прокси-план
    deps._require_active_subscription.assert_not_awaited()
    send = deps.MessageManager.send_or_edit
    assert ("добавить Нидерланды" in send.await_args.args[2] or "server=nl" in send.await_args.args[2])
