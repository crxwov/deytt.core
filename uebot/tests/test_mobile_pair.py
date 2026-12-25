"""Regression coverage for Telegram deep-link mobile pairing."""

from types import SimpleNamespace

import pytest

from handlers._auth import start


def test_pair_payload_parser_accepts_web_and_native_challenges():
    challenge = "Abcdefghijklmnopqrstuvwx12345678"
    assert start._parse_mobile_pair_challenge(f"/start app_{challenge}") == challenge
    assert start._parse_mobile_pair_challenge(f"/start web_{challenge}") == challenge
    assert start._parse_mobile_pair_challenge("/start ref_12345") is None
    assert start._parse_mobile_pair_challenge("/start app_invalid!") is None


def test_pair_code_digest_uses_api_domain_and_binding(monkeypatch):
    import hashlib
    import hmac

    monkeypatch.setattr(start, "BOT_TOKEN", "123456:TEST-token_not_real")
    challenge = "Abcdefghijklmnopqrstuvwx12345678"
    code = "042731"
    message = b"deytt-mobile-pair:v1:" + challenge.encode("ascii") + b":" + code.encode("ascii")
    expected = hmac.new(start.BOT_TOKEN.encode(), message, hashlib.sha256).hexdigest()
    assert start._mobile_pair_code_digest(challenge, code) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["app", "web"])
async def test_start_sends_code_only_after_matching_challenge(monkeypatch, prefix):
    challenge = "Abcdefghijklmnopqrstuvwx12345678"
    replies = []
    message = SimpleNamespace(
        text=f"/start {prefix}_{challenge}",
        from_user=SimpleNamespace(id=42001, username="Mixed_User", first_name="Tester"),
        chat=SimpleNamespace(id=42001),
        answer=lambda value: _append_reply(replies, value),
        bot=SimpleNamespace(),
    )

    async def fake_fetchrow(sql, *args):
        assert "username_hint=$6" in sql
        assert args[1] == 42001
        assert args[2] == "mixed_user"
        assert args[3].startswith("v2") == (prefix == "app")
        assert args[6] == (prefix == "app")
        return {"challenge_hash": args[0]}

    async def no_op(*args, **kwargs):
        return None

    async def get_user(*args, **kwargs):
        return {"lang": "ru", "onboarding_completed_at": 1}

    async def is_blocked(*args, **kwargs):
        return False

    async def no_referral(*args, **kwargs):
        return None

    async def is_member(*args, **kwargs):
        return True

    monkeypatch.setattr(start.Database, "fetchrow", fake_fetchrow)
    monkeypatch.setattr(start.Database, "get_user", get_user)
    monkeypatch.setattr(start.Database, "is_blocked", is_blocked)
    monkeypatch.setattr(start.Database, "ensure_sales_user", no_op)
    monkeypatch.setattr(start.Database, "activate_trial", no_op)
    monkeypatch.setattr(start.Database, "reward_referral_on_join", no_referral)
    monkeypatch.setattr(start.Database, "log_action", no_op)
    monkeypatch.setattr(start, "show_main_menu", no_op)
    monkeypatch.setattr(start, "ensure_required_channel_member", is_member)
    monkeypatch.setattr(start, "BOT_TOKEN", "test-bot-token")
    monkeypatch.setattr(start.secrets, "randbelow", lambda _limit: 42731)

    await start.cmd_start(message, SimpleNamespace(clear=no_op))

    assert len(replies) == 1
    assert ("768760" if prefix == "app" else "042731") in replies[0]
    assert "5 минут" in replies[0]


@pytest.mark.asyncio
async def test_start_rejects_pairing_in_group_chat(monkeypatch):
    challenge = "Abcdefghijklmnopqrstuvwx12345678"
    replies = []
    message = SimpleNamespace(
        text=f"/start app_{challenge}",
        from_user=SimpleNamespace(id=42001, username="Victim_User", first_name="Victim"),
        chat=SimpleNamespace(id=-100999999, type="supergroup"),
        reply=lambda value: _append_reply(replies, value),
        answer=lambda value: _append_reply(replies, value),
        bot=SimpleNamespace(),
    )

    fetchrow_called = []

    async def fake_fetchrow(sql, *args):
        fetchrow_called.append((sql, args))
        return None

    async def no_op(*args, **kwargs):
        return None

    async def get_user(*args, **kwargs):
        return {"lang": "ru", "onboarding_completed_at": 1}

    async def is_blocked(*args, **kwargs):
        return False

    async def is_member(*args, **kwargs):
        return True

    monkeypatch.setattr(start.Database, "fetchrow", fake_fetchrow)
    monkeypatch.setattr(start.Database, "get_user", get_user)
    monkeypatch.setattr(start.Database, "is_blocked", is_blocked)
    monkeypatch.setattr(start.Database, "ensure_sales_user", no_op)
    monkeypatch.setattr(start.Database, "activate_trial", no_op)
    monkeypatch.setattr(start.Database, "reward_referral_on_join", no_op)
    monkeypatch.setattr(start.Database, "log_action", no_op)
    monkeypatch.setattr(start, "show_main_menu", no_op)
    monkeypatch.setattr(start, "ensure_required_channel_member", is_member)

    await start.cmd_start(message, SimpleNamespace(clear=no_op))

    # Verification: challenge must NOT be bound in DB and OTP must NOT be sent to group
    assert not any("tg_mobile_pair_challenges" in call[0] for call in fetchrow_called)
    assert any("личном диалоге" in reply for reply in replies)
    assert not any("код для подтверждения входа" in reply for reply in replies)


async def _append_reply(replies, value):
    replies.append(value)
