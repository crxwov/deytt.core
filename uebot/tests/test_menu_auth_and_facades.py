"""Smoke every registered menu/auth route and modular facade without Telegram I/O."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from handlers import admin, auth, keys, menu, support
from handlers._auth import start as auth_start
from handlers._menu import common as menu_common
from handlers._menu import settings as menu_settings


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


class Callback:
    def __init__(self, data="back_main", user_id=101):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id, username="buyer")
        self.message = SimpleNamespace(chat=SimpleNamespace(id=user_id), delete=AsyncMock())
        self.bot = SimpleNamespace(send_message=AsyncMock())
        self.answer = AsyncMock()


@pytest.mark.asyncio
async def test_main_menu_marks_every_active_paid_plan_as_manageable(monkeypatch):
    user = {
        "lang": "ru", "access_type": "premium",
        "subscription_expires_at": utcnow() + timedelta(days=10),
        "subscription_tariff_code": "pro",
    }
    monkeypatch.setattr(menu.Database, "get_user", AsyncMock(return_value=user))
    monkeypatch.setattr(menu.Database, "_pool", None)
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu.MessageManager, "send_or_edit", send)

    await menu.show_main_menu(SimpleNamespace(), 101, 101, "buyer")

    assert "deytt./pro" in send.await_args.args[2]
    buttons = [button for row in send.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
    subscription_button = next(button for button in buttons if button.callback_data == "menu_subscription")
    assert "моя подписка" in subscription_button.text
    assert any(button.callback_data == "menu_settings" for button in buttons)


@pytest.mark.asyncio
async def test_main_menu_uses_saved_device_limit_for_plan_name(monkeypatch):
    user = {
        "lang": "ru", "access_type": "premium",
        "subscription_expires_at": utcnow() + timedelta(days=10),
        "subscription_tariff_code": "ultra", "subscription_device_limit": 20,
    }
    monkeypatch.setattr(menu.Database, "get_user", AsyncMock(return_value=user))
    monkeypatch.setattr(menu.Database, "_pool", None)
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu.MessageManager, "send_or_edit", send)

    await menu.show_main_menu(SimpleNamespace(), 101, 101, "buyer")

    assert "deytt./max" in send.await_args.args[2]


@pytest.mark.asyncio
async def test_required_channel_check_returns_to_main_menu(monkeypatch):
    from handlers._auth import start as auth_start

    callback = Callback("required_channel_check")
    finish = AsyncMock()
    monkeypatch.setattr(auth_start, "_finish_start_onboarding", finish)

    await menu.required_channel_check(callback)

    callback.answer.assert_awaited_once()
    finish.assert_awaited_once_with(callback.bot, callback.message.chat.id, callback.from_user.id, "buyer")


@pytest.mark.parametrize("data", ["help_awg", "help_hysteria", "help_choose", "help_problems", "help_connect"])
@pytest.mark.asyncio
async def test_every_faq_callback_renders_content(monkeypatch, data):
    callback = Callback(data)
    monkeypatch.setattr(menu_common, "_get_user_lang", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu.MessageManager, "send_or_edit", send)

    await menu.show_faq(callback)

    callback.answer.assert_awaited_once()
    assert send.await_args.args[2] != "error_generic"


@pytest.mark.parametrize("data", ["instruction_hysteria", "instruction_awg"])
@pytest.mark.asyncio
async def test_every_instruction_callback_renders_content(monkeypatch, data):
    callback = Callback(data)
    monkeypatch.setattr(menu_common, "_get_user_lang", AsyncMock(return_value="ru"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu.MessageManager, "send_or_edit", send)

    await menu.show_instruction(callback)

    callback.answer.assert_awaited_once()
    assert len(send.await_args.args[2]) > 20


@pytest.mark.asyncio
async def test_language_change_is_persisted_and_returns_to_menu(monkeypatch):
    callback = Callback("lang_en")
    update = AsyncMock()
    log = AsyncMock()
    show = AsyncMock()
    monkeypatch.setattr(menu.Database, "update_language", update)
    monkeypatch.setattr(menu.Database, "log_action", log)
    monkeypatch.setattr(menu_common, "_show_main_menu", show)

    await menu.change_language(callback)

    update.assert_awaited_once_with(101, "en")
    log.assert_awaited_once_with(101, "language_changed", "en")
    show.assert_awaited_once_with(callback)


@pytest.mark.asyncio
async def test_theme_change_is_persisted_and_rerenders_selector(monkeypatch):
    callback = Callback("theme_select_theme1")
    update = AsyncMock(return_value=True)
    render = AsyncMock()
    monkeypatch.setattr(menu.Database, "update_theme", update)
    monkeypatch.setattr(menu_common, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(menu_settings, "_render_theme_select", render)

    await menu.change_theme(callback)

    update.assert_awaited_once_with(101, "theme1")
    render.assert_awaited_once_with(callback)


@pytest.mark.asyncio
async def test_settings_page_uses_settings_banner_not_theme_selector_banner(monkeypatch):
    callback = Callback("menu_settings")
    monkeypatch.setattr(menu_common, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(menu_settings.Database, "get_user", AsyncMock(return_value={}))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu_settings.MessageManager, "send_or_edit", send)

    await menu_settings.show_settings(callback)

    assert send.await_args.kwargs["banner_name"] == "settings"


@pytest.mark.asyncio
async def test_theme_selector_uses_theme_banner(monkeypatch):
    callback = Callback("settings_theme")
    monkeypatch.setattr(menu_common, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(menu_common, "_get_user_theme", AsyncMock(return_value="theme1"))
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(menu_settings.MessageManager, "send_or_edit", send)

    await menu_settings._render_theme_select(callback)

    assert send.await_args.kwargs["banner_name"] == "theme"


@pytest.mark.parametrize(
    ("text", "invitee", "expected"),
    [
        ("/start ref_42", 101, 42),
        ("/start ref_101", 101, None),
        ("/start ref_-1", 101, None),
        ("/start ref_١٢", 101, None),
        ("/start", 101, None),
        (None, 101, None),
    ],
)
def test_referral_payload_parser(text, invitee, expected):
    assert auth._parse_referrer_tg_id(text, invitee) == expected


@pytest.mark.asyncio
async def test_start_registers_user_rewards_referral_and_opens_menu(monkeypatch):
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=101, username="buyer", first_name="Buyer"),
        text="/start ref_42", bot=SimpleNamespace(send_message=AsyncMock()),
        chat=SimpleNamespace(id=101),
    )
    state = SimpleNamespace(clear=AsyncMock())
    users = [None, {"lang": "ru", "onboarding_completed_at": None}]
    monkeypatch.setattr(auth.Database, "get_user", AsyncMock(side_effect=users))
    monkeypatch.setattr(auth.Database, "is_blocked", AsyncMock(return_value=False))
    ensure = AsyncMock()
    monkeypatch.setattr(auth.Database, "ensure_sales_user", ensure)
    monkeypatch.setattr(auth.Database, "reward_referral_on_join", AsyncMock(return_value=42))
    mark = AsyncMock()
    monkeypatch.setattr(auth.Database, "mark_onboarding_completed", mark)
    monkeypatch.setattr(auth.Database, "log_action", AsyncMock())
    show = AsyncMock()
    notify = AsyncMock()
    monkeypatch.setattr(auth_start, "show_main_menu", show)
    monkeypatch.setattr(auth_start, "_send_referral_reward_notifications", notify)
    monkeypatch.setattr(auth_start, "ensure_required_channel_member", AsyncMock(return_value=True))

    await auth.cmd_start(message, state)

    ensure.assert_awaited_once_with(101, "buyer", "Buyer", 42)
    mark.assert_awaited_once_with(101)
    show.assert_awaited_once_with(message.bot, 101, 101, "buyer")
    notify.assert_awaited_once_with(message.bot, 101, 42, "ru")


@pytest.mark.asyncio
async def test_blocked_start_does_not_register_or_reward(monkeypatch):
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=101, username=None, first_name=None),
        text="/start", bot=SimpleNamespace(), chat=SimpleNamespace(id=101),
    )
    state = SimpleNamespace(clear=AsyncMock())
    monkeypatch.setattr(auth.Database, "get_user", AsyncMock(return_value={"lang": "ru"}))
    monkeypatch.setattr(auth.Database, "is_blocked", AsyncMock(return_value=True))
    ensure = AsyncMock()
    monkeypatch.setattr(auth.Database, "ensure_sales_user", ensure)
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(auth.MessageManager, "send_or_edit", send)

    await auth.cmd_start(message, state)

    ensure.assert_not_awaited()
    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_payment_support_command_uses_user_language_and_direct_support_link(monkeypatch):
    answer = AsyncMock()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=101),
        answer=answer,
    )
    monkeypatch.setattr(auth.Database, "get_user", AsyncMock(return_value={"lang": "ru"}))

    await auth.payment_support(message)

    answer.assert_awaited_once()
    assert "оплат" in answer.await_args.args[0]
    markup = answer.await_args.kwargs["reply_markup"]
    assert markup.inline_keyboard[0][0].url == "https://t.me/deytt_support"


@pytest.mark.parametrize(
    "handler,banner_name",
    [
        (auth.menu_info, "info"),
        (auth.info_privacy, "privacy"),
        (auth.info_agreement, "agreement"),
    ],
)
@pytest.mark.asyncio
async def test_every_information_document_handler_renders(monkeypatch, handler, banner_name):
    callback = Callback()
    send = AsyncMock(return_value=1)
    monkeypatch.setattr(auth.MessageManager, "send_or_edit", send)

    await handler(callback)

    callback.answer.assert_awaited_once()
    assert "deytt" in send.await_args.args[2].lower() or "политик" in send.await_args.args[2].lower()
    assert send.await_args.kwargs["banner_name"] == banner_name


@pytest.mark.asyncio
async def test_every_keys_facade_delegates_to_the_modular_implementation(monkeypatch):
    callback = Callback()
    cases = [
        (keys.show_my_keys, keys._callbacks, "show_my_keys"),
        (keys.manage_hysteria, keys._callbacks, "manage_hysteria"),
        (keys.manage_awg, keys._callbacks, "manage_awg"),
        (keys.create_keys, keys._callbacks, "create_keys"),
        (keys.who_connected, keys._callbacks, "who_connected"),
        (keys.confirm_reset_keys, keys._reset, "confirm_reset_keys"),
        (keys.reset_all_keys, keys._reset, "reset_all_keys"),
        (keys.reset_single_protocol, keys._reset, "reset_single_protocol"),
    ]
    for facade, module, target_name in cases:
        target = AsyncMock()
        monkeypatch.setattr(module, target_name, target)
        await facade(callback)
        target.assert_awaited_once()
        assert target.await_args.args[0] is callback
        assert target.await_args.kwargs["deps"] is keys


@pytest.mark.asyncio
async def test_every_support_facade_delegates_to_the_modular_implementation(monkeypatch):
    callback, message, state = Callback(), SimpleNamespace(), SimpleNamespace()
    cases = [
        (support.start_ticket_flow, support._tickets, "start_ticket_flow", (callback,)),
        (support.ticket_select_category, support._tickets, "ticket_select_category", (callback, state)),
        (support.ticket_select_protocol, support._tickets, "ticket_select_protocol", (callback, state)),
        (support.ticket_add_details, support._tickets, "ticket_add_details", (callback, state)),
        (support.process_ticket_details, support._tickets, "process_ticket_details", (message, state)),
        (support.ticket_edit_details, support._tickets, "ticket_edit_details", (callback, state)),
        (support.send_ticket, support._tickets, "send_ticket", (callback, state)),
        (support.back_to_ticket_category, support._tickets, "back_to_ticket_category", (callback, state)),
        (support.start_support_flow, support._survey, "start_support_flow", (callback,)),
        (support.support_confirmed, support._survey, "support_confirmed", (callback, state)),
        (support.survey_proto_choice, support._survey, "survey_proto_choice", (callback, state)),
        (support.survey_back_step, support._survey, "survey_back_step", (callback, state)),
        (support.survey_back_to_start, support._survey, "survey_back_to_start", (callback, state)),
        (support.process_survey_answer, support._survey, "process_survey_answer", (callback, state)),
        (support.support_request_description, support._survey, "support_request_description", (callback, state)),
        (support.process_support_description, support._survey, "process_support_description", (message, state)),
        (support.send_support_survey, support._survey, "send_support_survey", (callback, state)),
        (support.back_to_support_confirm, support._survey, "back_to_support_confirm", (callback, state)),
        (support.close_ticket, support._tickets, "close_ticket", (callback, state)),
        (support.handle_group_messages, support._group, "handle_group_messages", (message,)),
        (support.forward_user_message_to_support, support._relay, "forward_user_message_to_support", (message,)),
    ]
    for facade, module, target_name, args in cases:
        target = AsyncMock()
        monkeypatch.setattr(module, target_name, target)
        await facade(*args)
        target.assert_awaited_once()
        assert target.await_args.kwargs["deps"] is support


@pytest.mark.parametrize(
    ("handler", "prefix", "database_method", "action"),
    [
        (admin.admin_unblock_user, "admin_unblock_", "unblock_user", "admin_unblocked"),
        (admin.admin_block_user, "admin_block_", "block_user", "admin_blocked"),
    ],
)
@pytest.mark.asyncio
async def test_admin_blocking_actions_require_admin_and_log_success(
    monkeypatch, handler, prefix, database_method, action,
):
    monkeypatch.setattr(admin, "ADMIN_TG_ID", 999)
    callback = Callback(f"{prefix}202", user_id=101)
    db_action = AsyncMock(return_value=True)
    monkeypatch.setattr(admin.Database, database_method, db_action)
    monkeypatch.setattr(admin.Database, "log_action", AsyncMock())
    monkeypatch.setattr(admin.MessageManager, "send_or_edit", AsyncMock(return_value=1))

    await handler(callback)
    db_action.assert_not_awaited()

    callback = Callback(f"{prefix}202", user_id=999)
    await handler(callback)
    db_action.assert_awaited_once_with(202)
    admin.Database.log_action.assert_awaited_once_with(202, action)
    admin.MessageManager.send_or_edit.assert_awaited_once()


@pytest.mark.parametrize("handler", [admin.admin_unblock_user, admin.admin_block_user])
@pytest.mark.asyncio
async def test_admin_callbacks_reject_non_numeric_ids(handler):
    callback = Callback("admin_action_not-a-number")
    await handler(callback)
    callback.answer.assert_awaited_once_with("❌ неверный id", show_alert=True)


@pytest.mark.asyncio
async def test_forget_profile_confirmation_removes_keys_and_user(monkeypatch):
    callback = Callback("forget_me_confirm")
    state = SimpleNamespace(clear=AsyncMock())
    remove = AsyncMock()
    forget = AsyncMock()
    monkeypatch.setattr(auth.Database, "get_user", AsyncMock(return_value={"lang": "ru", "blocked_at": None}))
    monkeypatch.setattr(auth.Database, "is_blocked", AsyncMock(return_value=False))
    monkeypatch.setattr(keys, "_sync_xray_clients", AsyncMock())
    monkeypatch.setattr(keys, "_remove_all_user_awg_peers", remove)
    monkeypatch.setattr(auth.Database, "forget_user_profile", forget)

    await auth.forget_me_confirm(callback, state)

    remove.assert_awaited_once_with(101)
    forget.assert_awaited_once_with(101)
    state.clear.assert_awaited_once()
    callback.bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_forget_profile_confirmation_blocks_banned_user(monkeypatch):
    callback = Callback("forget_me_confirm")
    state = SimpleNamespace(clear=AsyncMock())
    remove = AsyncMock()
    forget = AsyncMock()
    monkeypatch.setattr(auth.Database, "get_user", AsyncMock(return_value={"lang": "ru", "blocked_at": "2026-01-01"}))
    monkeypatch.setattr(keys, "_remove_all_user_awg_peers", remove)
    monkeypatch.setattr(auth.Database, "forget_user_profile", forget)

    await auth.forget_me_confirm(callback, state)

    remove.assert_not_awaited()
    forget.assert_not_awaited()
    state.clear.assert_not_awaited()
    callback.answer.assert_awaited_once()


@pytest.mark.asyncio
async def test_language_change_rejects_unsupported_language(monkeypatch):
    callback = Callback("lang_<script>")
    update = AsyncMock()
    monkeypatch.setattr(menu.Database, "update_language", update)

    await menu.change_language(callback)

    update.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_ticket_escapes_username_and_blocks_open_ticket_bypass(monkeypatch):
    from handlers._support import tickets as support_tickets

    callback = Callback("ticket_send")
    callback.from_user.username = "<b>admin</b>"
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={
            "ticket_category": "other",
            "ticket_protocol": None,
            "ticket_details": "some details here",
        }),
        clear=AsyncMock(),
    )
    monkeypatch.setattr(support, "_get_user_lang", AsyncMock(return_value="ru"))
    monkeypatch.setattr(support.MessageManager, "send_or_edit", AsyncMock(return_value=1))
    monkeypatch.setattr(support.Database, "get_recent_actions", AsyncMock(return_value=[]))
    create_ticket = AsyncMock()
    monkeypatch.setattr(support.Database, "create_ticket", create_ticket)
    monkeypatch.setattr(support.Database, "count_open_tickets", AsyncMock(return_value=1))

    await support_tickets.send_ticket(callback, state, deps=support)
    create_ticket.assert_not_awaited()
    callback.bot.send_message.assert_not_awaited()

    monkeypatch.setattr(support.Database, "count_open_tickets", AsyncMock(return_value=0))
    await support_tickets.send_ticket(callback, state, deps=support)
    create_ticket.assert_awaited_once()
    sent_html = callback.bot.send_message.await_args.args[1]
    assert "@&lt;b&gt;admin&lt;/b&gt;" in sent_html


@pytest.mark.asyncio
async def test_survey_rejects_invalid_answer_tokens(monkeypatch):
    from handlers._support import survey as support_survey

    callback = Callback("survey_app_version_<b>injected</b>")
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={
            "survey_step": 0,
            "survey_answers": {},
            "survey_protocol": "hysteria",
        }),
        update_data=AsyncMock(),
    )
    monkeypatch.setattr(support, "_get_user_lang", AsyncMock(return_value="ru"))

    await support_survey.process_survey_answer(callback, state, deps=support)

    state.update_data.assert_not_awaited()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/start ad_tonads", "ad_tonads"),
        ("/start AD_TonAds_1", "ad_tonads_1"),
        ("/start src_tt", "src_tt"),
        ("/start ref_42", None),
        ("/start app_abcdef1234567890abcdef123456", None),
        ("/start web_abcdef1234567890abcdef123456", None),
        ("/start ad_bad!", None),
        ("/start", None),
        (None, None),
    ],
)
def test_source_tag_parser(text, expected):
    assert auth._parse_source_tag(text) == expected


@pytest.mark.asyncio
async def test_start_logs_source_tag_without_referral_reward(monkeypatch):
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=202, username="visitor", first_name="Visitor"),
        text="/start ad_tonads",
        bot=SimpleNamespace(send_message=AsyncMock()),
        chat=SimpleNamespace(id=202),
    )
    state = SimpleNamespace(clear=AsyncMock())
    monkeypatch.setattr(
        auth.Database,
        "get_user",
        AsyncMock(return_value={"lang": "ru", "access_type": "none", "trial_used_at": None, "onboarding_completed_at": "2026-01-01"}),
    )
    monkeypatch.setattr(auth.Database, "is_blocked", AsyncMock(return_value=False))
    ensure = AsyncMock()
    monkeypatch.setattr(auth.Database, "ensure_sales_user", ensure)
    log_action = AsyncMock()
    monkeypatch.setattr(auth.Database, "log_action", log_action)
    monkeypatch.setattr(auth.Database, "reward_referral_on_join", AsyncMock(return_value=None))
    monkeypatch.setattr(auth.Database, "activate_trial", AsyncMock(return_value=False))
    monkeypatch.setattr(auth_start, "show_main_menu", AsyncMock())
    monkeypatch.setattr(auth_start, "ensure_required_channel_member", AsyncMock(return_value=True))

    await auth.cmd_start(message, state)

    ensure.assert_awaited_once_with(202, "visitor", "Visitor", None)
    log_action.assert_any_await(202, "start_source", "ad_tonads")


@pytest.mark.asyncio
async def test_admin_ad_stats_command(monkeypatch):
    from handlers import admin

    monkeypatch.setattr(admin, "ADMIN_TG_ID", 999)
    stats_mock = AsyncMock(
        return_value=[{"tag": "ad_tonads", "clicks": 12, "unique_users": 9, "paid_users": 2}]
    )
    monkeypatch.setattr(admin.Database, "get_start_source_stats", stats_mock)

    non_admin_msg = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        text="/ad_stats",
        reply=AsyncMock(),
    )
    await admin.cmd_ad_stats(non_admin_msg)
    stats_mock.assert_not_awaited()
    non_admin_msg.reply.assert_not_awaited()

    admin_msg = SimpleNamespace(
        from_user=SimpleNamespace(id=999),
        text="/ad_stats tonads",
        reply=AsyncMock(),
    )
    await admin.cmd_ad_stats(admin_msg)
    stats_mock.assert_awaited_once_with(tag="ad_tonads")
    reply_text = admin_msg.reply.await_args.args[0]
    assert "ad_tonads" in reply_text
    assert "переходов: 12" in reply_text
    assert "уников: 9" in reply_text
    assert "оплатили: 2" in reply_text


