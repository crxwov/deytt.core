"""Bridge boundaries with synthetic database/provisioning helpers only."""

import asyncio
from datetime import datetime, timedelta
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from payments import miniapp_keys as mk
from utils import key_operations as ko

pytestmark = pytest.mark.asyncio
PREFIX = "/internal/miniapp/keys/"
HEADERS = {"X-Miniapp-Token": "synthetic-secret"}


@pytest.fixture
def state(monkeypatch):
    state = SimpleNamespace(
        user={"tg_id": 12, "username": "tester", "access_type": "premium", "blocked_at": None,
              "subscription_tariff_code": "plus", "subscription_expires_at": None},
        token="synthetic-existing-token", clients=[], events=[], next_id=1,
        fail_create=False, fail_deactivate=False, fail_rotate=False,
        member=SimpleNamespace(status="member"), member_error=False,
        removing_error=False, active=0, max_active=0, sync_ok=True,
    )
    async def get_user(owner):
        assert owner == 12
        return state.user
    async def active(owner):
        expiry = state.user.get("subscription_expires_at")
        return expiry is None or expiry > datetime.utcnow()
    async def membership(channel, owner):
        assert owner == 12 and channel == "@synthetic_channel"
        if state.member_error:
            raise RuntimeError("secret-profile-private-address")
        return state.member
    async def save_membership(owner, is_member):
        state.events.append(("membership", owner, is_member))
    async def get_clients(owner):
        return [dict(c) for c in state.clients]
    async def get_client(owner, kind):
        return next((dict(c) for c in state.clients if c["type"] == kind), None)
    async def get_token(owner):
        return state.token
    async def rotate(owner):
        state.events.append(("rotate", owner))
        if state.fail_rotate:
            return None
        state.token = "synthetic-rotated-token"
        return state.token
    async def create(**values):
        state.events.append(("create", values["tg_id"], values["client_type"]))
        if state.fail_create:
            return None
        state.clients.append({"id": state.next_id, "name": values["name"], "type": values["client_type"],
                              "config": values["config"], "client_pubkey": "synthetic-peer"})
        state.next_id += 1
        return state.next_id - 1
    async def deactivate(owner, kind):
        state.events.append(("deactivate", kind))
        if state.fail_deactivate:
            return False
        state.clients[:] = [c for c in state.clients if c["type"] != kind]
        return True
    async def execute(query, owner):
        assert owner == 12 and query.startswith("DELETE FROM")
        state.events.append(("delete", query.split()[2], owner))
    async def ensure15(owner, username):
        state.active += 1
        state.max_active = max(state.max_active, state.active)
        await asyncio.sleep(0.01)
        created = []
        if not any(c["type"] == "wireguard" for c in state.clients):
            created = [{"id": state.next_id, "name": "awg15", "type": "wireguard", "client_pubkey": "peer15"}]
            state.clients.extend(created)
            state.next_id += 1
        state.active -= 1
        state.events.append(("ensure", "wireguard"))
        return created
    async def ensure31(owner, username):
        created = []
        if not any(c["type"] == "wireguard31" for c in state.clients):
            created = [{"id": state.next_id, "name": "awg31", "type": "wireguard31", "client_pubkey": "peer31"}]
            state.clients.extend(created)
            state.next_id += 1
        state.events.append(("ensure", "wireguard31"))
        return created
    async def remove(owner):
        state.events.append(("remove", owner))
        if state.removing_error:
            raise RuntimeError("secret-peer-and-private-address")
    async def sync():
        state.events.append(("sync",))
        return state.sync_ok
    state.bot = SimpleNamespace(get_chat_member=membership)
    state.deps = SimpleNamespace(
        Database=mk.Database, AWG15_SERVERS=[{"port": 1}], AWG31_SERVERS=[{"port": 2}],
        AWG31_BETA_ENABLED=True, _ensure_awg15_config=ensure15, _ensure_awg31_configs=ensure31,
        _remove_all_user_awg_peers=remove, _generate_hysteria_url=lambda token: "https://synthetic.example/sub/" + token,
        _sync_xray_clients=sync,
    )
    for name, value in {
        "get_user": get_user, "is_subscription_active": active, "set_channel_membership_check": save_membership,
        "get_user_clients": get_clients, "get_client_by_type": get_client, "get_sub_token": get_token,
        "regenerate_sub_token": rotate, "create_client": create, "deactivate_user_clients": deactivate,
        "execute": execute, "log_action": AsyncMock(),
    }.items():
        monkeypatch.setattr(mk.Database, name, value)
    monkeypatch.setattr(mk, "MINIAPP_INTERNAL_TOKEN", "synthetic-secret")
    monkeypatch.setattr(mk, "REQUIRED_CHANNEL_ID", "@synthetic_channel")
    monkeypatch.setattr(mk, "_key_service", lambda: state.deps)
    assert not ko._owner_operations
    return state


def client(state):
    app = web.Application()
    app.router.add_post(PREFIX + "generate", lambda r: mk.handle_miniapp_keys_generate(r, state.bot))
    app.router.add_post(PREFIX + "reset", lambda r: mk.handle_miniapp_keys_reset(r, state.bot))
    return TestClient(TestServer(app))


@pytest.mark.parametrize("action", ["generate", "reset"])
@pytest.mark.parametrize("token", [None, "wrong", "synthetic-secret"])
async def test_auth_precedes_owner_lookup(state, monkeypatch, action, token):
    if token == "synthetic-secret":
        monkeypatch.setattr(mk, "MINIAPP_INTERNAL_TOKEN", "")
    mk.Database.get_user = AsyncMock(side_effect=AssertionError("must not query"))
    async with client(state) as c:
        response = await c.post(PREFIX + action, json={"tg_id": 12},
                                headers={} if token is None else {"X-Miniapp-Token": token})
        assert response.status == 403
        assert await response.json() == {"ok": False, "error": "forbidden"}


@pytest.mark.parametrize("body", [[], {"tg_id": True}, {"tg_id": 1.5}, {"tg_id": "no"}, {"tg_id": 0}, {"tg_id": 2**63}])
async def test_invalid_owner(state, body):
    async with client(state) as c:
        response = await c.post(PREFIX + "generate", json=body, headers=HEADERS)
        assert response.status == 400
    assert not state.events


@pytest.mark.parametrize("change,error", [
    ({"blocked_at": datetime.utcnow()}, "blocked"),
    ({"access_type": "none"}, "subscription_required"),
    ({"subscription_expires_at": datetime.utcnow() - timedelta(days=1)}, "subscription_required"),
    ({"subscription_tariff_code": "proxy_only-px10x1"}, "proxy_only"),
    ({"subscription_tariff_code": "custom_0_1-px10x1"}, "proxy_only"),
])
@pytest.mark.parametrize("action", ["generate", "reset"])
async def test_account_guards_precede_mutation(state, change, error, action):
    state.user.update(change)
    async with client(state) as c:
        response = await c.post(PREFIX + action, json={"tg_id": 12}, headers=HEADERS)
        assert response.status == 403
        assert (await response.json())["error"] == error
    assert not state.events and not ko._owner_operations


async def test_unknown_user(state):
    state.user = None
    async with client(state) as c:
        response = await c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS)
        assert response.status == 404


@pytest.mark.parametrize("status,is_member,allowed", [
    ("member", False, True), ("administrator", False, True), ("creator", False, True),
    ("owner", False, True), ("restricted", True, True), ("restricted", False, False),
    ("left", False, False), ("kicked", False, False),
])
async def test_trial_membership_matches_bot_policy(state, status, is_member, allowed):
    state.user.update(access_type="trial", subscription_expires_at=datetime.utcnow() + timedelta(days=1))
    state.member = SimpleNamespace(status=status, is_member=is_member)
    async with client(state) as c:
        response = await c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS)
        assert response.status == (200 if allowed else 403)
    assert state.events[0] == ("membership", 12, allowed)
    if not allowed:
        assert len(state.events) == 1


async def test_membership_failure_is_generic(state, caplog):
    state.member_error = True
    async with client(state) as c:
        response = await c.post(PREFIX + "reset", json={"tg_id": 12}, headers=HEADERS)
        assert response.status == 503
        assert (await response.json())["error"] == "channel_check_unavailable"
    assert "secret-profile" not in caplog.text and not state.events


async def test_absent_channel_is_closed(state, monkeypatch):
    monkeypatch.setattr(mk, "REQUIRED_CHANNEL_ID", "")
    async with client(state) as c:
        response = await c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS)
        assert response.status == 503
    assert not state.events


async def test_generate_is_idempotent_serialized_and_preserves_token(state):
    async with client(state) as c:
        first, second = await asyncio.gather(*[
            c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS) for _ in range(2)
        ])
        assert first.status == second.status == 200
        outputs = [await first.json(), await second.json()]
    assert sorted(o["generated_happ"] for o in outputs) == [0, 1]
    assert sorted(o["generated_awg15"] for o in outputs) == [0, 1]
    assert sorted(o["generated_awg31"] for o in outputs) == [0, 1]
    assert state.token == "synthetic-existing-token" and state.max_active == 1
    assert len(state.clients) == 3 and not ko._owner_operations
    assert all(set(o) == {"ok", "generated_happ", "generated_awg15", "generated_awg31", "removed_awg"} for o in outputs)


async def test_retry_after_failed_sync_runs_sync_with_no_new_client(state):
    state.sync_ok = False
    async with client(state) as c:
        first = await c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS)
        assert first.status == 502
        state.sync_ok = True
        second = await c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS)
        assert second.status == 200 and (await second.json())["generated_happ"] == 0
    assert state.events.count(("sync",)) == 2


@pytest.mark.parametrize("scope", ["all", "awg"])
async def test_failed_peer_removal_aborts_before_deactivation_or_rotation(state, scope, caplog):
    state.removing_error = True
    async with client(state) as c:
        response = await c.post(PREFIX + "reset", json={"tg_id": 12, "scope": scope}, headers=HEADERS)
        assert response.status == 502
        assert await response.json() == {"ok": False, "error": "keys_unavailable"}
    assert not any(e[0] in {"deactivate", "rotate", "ensure", "create", "delete"} for e in state.events)
    assert "secret-peer" not in caplog.text


@pytest.mark.parametrize("scope", ["all", "awg", "happ"])
async def test_reset_scope_isolation_and_both_awg_variants(state, scope):
    state.clients = [
        {"id": 1, "name": "old15", "type": "wireguard", "client_pubkey": "synthetic15"},
        {"id": 2, "name": "old31", "type": "wireguard31", "client_pubkey": "synthetic31"},
        {"id": 3, "name": "oldhapp", "type": "hysteria", "config": json.dumps({"sub_token": state.token})},
    ]
    async with client(state) as c:
        response = await c.post(PREFIX + "reset", json={"tg_id": 12, "scope": scope}, headers=HEADERS)
        assert response.status == 200
        output = await response.json()
    if scope == "happ":
        assert output["removed_awg"] == output["generated_awg15"] == output["generated_awg31"] == 0
        assert not any(e[0] in {"remove", "ensure"} for e in state.events)
    else:
        assert output["removed_awg"] == 2 and output["generated_awg15"] == output["generated_awg31"] == 1
    if scope == "awg":
        assert state.token == "synthetic-existing-token" and output["generated_happ"] == 0
        assert not any(e[0] in {"rotate", "create", "delete", "sync"} for e in state.events)
    else:
        assert state.token == "synthetic-rotated-token" and output["generated_happ"] == 1
        assert ("delete", "happ_devices", 12) in state.events
    assert len(state.clients) == 3


@pytest.mark.parametrize("action,scope", [("generate", "all"), ("reset", "all"), ("reset", "awg"), ("reset", "happ")])
async def test_beta_preflight_before_mutation_but_happ_available(state, action, scope):
    state.deps.AWG31_BETA_ENABLED = False
    async with client(state) as c:
        response = await c.post(PREFIX + action, json={"tg_id": 12, "scope": scope}, headers=HEADERS)
        assert response.status == (200 if scope == "happ" else 503)
    if scope != "happ":
        assert len(state.events) == 1


@pytest.mark.parametrize("failure", ["fail_create", "fail_deactivate", "fail_rotate"])
async def test_silent_database_helper_failures_are_not_success(state, failure):
    setattr(state, failure, True)
    async with client(state) as c:
        response = await c.post(PREFIX + "reset", json={"tg_id": 12, "scope": "happ"}, headers=HEADERS)
        assert response.status == 502
    assert not ko._owner_operations


async def test_lock_capacity_wait_timeout_and_idle_cleanup(state, monkeypatch):
    monkeypatch.setattr(ko, "MAX_OWNER_OPERATIONS", 1)
    monkeypatch.setattr(ko, "OWNER_WAIT_SECONDS", 0.001)
    async with ko.owner_key_operation(12):
        with pytest.raises(ko.OwnerKeysBusy) as busy:
            async with ko.owner_key_operation(13):
                pass
        assert "busy" in str(busy.value)
        with pytest.raises(ko.OwnerKeysBusy):
            async with ko.owner_key_operation(12):
                pass
        assert len(ko._owner_operations) == 1
    assert not ko._owner_operations


async def test_cancelled_waiter_does_not_leak_owner_lock(state):
    async def wait_for_owner():
        async with ko.owner_key_operation(12):
            pass
    async with ko.owner_key_operation(12):
        waiter = asyncio.create_task(wait_for_owner())
        await asyncio.sleep(0)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert ko._owner_operations[12].users == 1
    assert not ko._owner_operations


@pytest.mark.parametrize("workflow", ["generate", "reset_all", "reset_awg31", "manage_awg31"])
async def test_chat_mutations_share_bridge_owner_lock(state, workflow):
    from handlers._keys.callbacks.generate import create_keys
    from handlers._keys.callbacks.manage import manage_awg31
    from handlers._keys.reset import reset_all_keys, reset_single_protocol

    deps = state.deps
    deps._get_user_lang = AsyncMock(return_value="ru")
    deps._require_main_key_subscription = AsyncMock(return_value=True)
    deps.MessageManager = SimpleNamespace(send_or_edit=AsyncMock())
    deps.asyncio = SimpleNamespace(sleep=AsyncMock())
    deps.t = lambda lang, key, **values: key
    deps.get_tips = lambda lang: []
    deps._show_keys_section = AsyncMock()
    deps.keys_created_kb = lambda **values: None
    deps.retry_or_back_kb = lambda *values: None
    deps.back_kb = lambda *values: None
    deps._awg_endpoint = lambda config: ("synthetic.example", 2)
    deps.AWG31_PORT = 2
    deps._remove_awg_peer_from_server = AsyncMock(return_value=True)
    deps._subscription_display_name = AsyncMock(return_value="synthetic")
    deps._generate_amnezia_url_for_description = lambda *values, **kwargs: "https://synthetic.example"
    deps.keys_manage_awg31_kb = lambda *values, **kwargs: None
    deps._amnezia_import_links = AsyncMock(return_value=("https://synthetic.example", []))
    deps.logger = SimpleNamespace(error=lambda *args, **kwargs: None)
    state.clients = [
        {"id": 1, "name": "old31", "type": "wireguard31", "config": "synthetic", "client_pubkey": "peer31"},
    ] if workflow.startswith("reset") else []
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=12, username="tester"), data="keys_reset_awg31",
        answer=AsyncMock(), bot=state.bot, message=SimpleNamespace(chat=SimpleNamespace(id=12)),
    )
    functions = {"generate": create_keys, "reset_all": reset_all_keys,
                 "reset_awg31": reset_single_protocol, "manage_awg31": manage_awg31}
    async with client(state) as c:
        # The bridge and chat entry points must wait on this exact same entry.
        async with ko.owner_key_operation(12):
            chat_task = asyncio.create_task(functions[workflow](callback, deps=deps))
            bridge_task = asyncio.create_task(c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS))
            for _ in range(100):
                if ko._owner_operations[12].users == 3:
                    break
                await asyncio.sleep(0.01)
            assert not any(e[0] in {"ensure", "create", "rotate", "deactivate", "remove"} for e in state.events)
            assert ko._owner_operations[12].users == 3
        _, response = await asyncio.gather(chat_task, bridge_task)
        assert response.status == 200
    assert state.max_active == 1
    assert sum(c["type"] == "wireguard31" for c in state.clients) == 1
    assert sum(c["type"] == "hysteria" for c in state.clients) == 1
    assert not ko._owner_operations


async def test_owner_request_queue_is_bounded(state, monkeypatch):
    monkeypatch.setattr(ko, "MAX_OWNER_REQUESTS", 1)
    async with ko.owner_key_operation(12):
        with pytest.raises(ko.OwnerKeysBusy):
            async with ko.owner_key_operation(12):
                pass
    assert not ko._owner_operations


@pytest.mark.parametrize("guard", ["subscription", "beta"])
async def test_chat_reset_rechecks_guards_after_waiting(state, guard):
    from handlers._keys.reset import reset_all_keys

    deps = state.deps
    deps._get_user_lang = AsyncMock(return_value="ru")
    deps._require_main_key_subscription = AsyncMock(return_value=True)
    deps.MessageManager = SimpleNamespace(send_or_edit=AsyncMock())
    deps.asyncio = SimpleNamespace(sleep=AsyncMock())
    deps.t = lambda lang, key: key
    deps.retry_or_back_kb = lambda lang: None
    deps.logger = SimpleNamespace(error=lambda *args, **kwargs: None)
    callback = SimpleNamespace(from_user=SimpleNamespace(id=12, username="tester"),
                               answer=AsyncMock(), bot=state.bot,
                               message=SimpleNamespace(chat=SimpleNamespace(id=12)))
    async with ko.owner_key_operation(12):
        task = asyncio.create_task(reset_all_keys(callback, deps=deps))
        for _ in range(100):
            if ko._owner_operations[12].users == 2:
                break
            await asyncio.sleep(0.01)
        assert ko._owner_operations[12].users == 2
        if guard == "subscription":
            deps._require_main_key_subscription.return_value = False
        else:
            deps.AWG31_BETA_ENABLED = False
    await task
    assert not state.events and not ko._owner_operations


@pytest.fixture
def forget_flow(state, monkeypatch):
    from importlib import import_module
    fm = import_module("handlers._auth.forget_me")
    from handlers import keys as key_service

    async def blocked(owner):
        assert owner == 12
        return bool(state.user and state.user.get("blocked_at") is not None)
    async def remove(owner):
        state.events.append(("forget_remove", owner, len(state.clients)))
    async def forget(owner):
        assert owner == 12
        state.events.append(("forget_profile", owner))
        state.user = None
        state.clients.clear()
    async def revoke(owner, **kwargs):
        assert owner == 12 and kwargs == {"reason": "forget_me"}
        state.events.append(("forget_revoke", owner))
    async def sync():
        state.events.append(("forget_sync",))
        return True
    monkeypatch.setattr(fm, "t", lambda lang, key: key)
    monkeypatch.setattr(fm.Database, "is_blocked", blocked)
    monkeypatch.setattr(fm.Database, "forget_user_profile", forget)
    monkeypatch.setattr(fm.admin_client, "revoke_user_plans", revoke)
    monkeypatch.setattr(key_service, "_remove_all_user_awg_peers", remove)
    monkeypatch.setattr(key_service, "_sync_xray_clients", sync)
    state.bot.send_message = AsyncMock()
    callback = SimpleNamespace(from_user=SimpleNamespace(id=12), answer=AsyncMock(),
                               message=SimpleNamespace(chat=SimpleNamespace(id=12), delete=AsyncMock()),
                               bot=state.bot)
    fsm = SimpleNamespace(clear=AsyncMock())
    return fm, callback, fsm


async def _wait_owner_requests(owner, count):
    for _ in range(100):
        if ko._owner_operations[owner].users == count:
            return
        await asyncio.sleep(0.01)
    assert ko._owner_operations[owner].users == count


@pytest.mark.parametrize("first", ["forget", "generate"])
async def test_confirmed_forget_serializes_with_bridge_generation(state, forget_flow, first):
    fm, callback, fsm = forget_flow
    async with client(state) as c:
        async with ko.owner_key_operation(12):
            if first == "forget":
                forget_task = asyncio.create_task(fm.forget_me_confirm(callback, fsm))
                await _wait_owner_requests(12, 2)
                generate_task = asyncio.create_task(c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS))
            else:
                generate_task = asyncio.create_task(c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS))
                await _wait_owner_requests(12, 2)
                forget_task = asyncio.create_task(fm.forget_me_confirm(callback, fsm))
            await _wait_owner_requests(12, 3)
            assert not state.events
        _, response = await asyncio.gather(forget_task, generate_task)
        assert response.status == (404 if first == "forget" else 200)
        # The absent owner cannot acquire any new keys on a subsequent request.
        event_count = len(state.events)
        retry = await c.post(PREFIX + "generate", json={"tg_id": 12}, headers=HEADERS)
        assert retry.status == 404 and len(state.events) == event_count
    assert state.user is None and not state.clients and not ko._owner_operations
    assert ("forget_remove", 12, 0 if first == "forget" else 3) in state.events
    assert state.events.count(("forget_profile", 12)) == 1
    fsm.clear.assert_awaited_once()
    callback.answer.assert_awaited_once_with("profile_deleted", show_alert=True)
    callback.bot.send_message.assert_awaited_once_with(12, "profile_deleted_restart")


async def test_forget_rechecks_late_block_after_owner_lock(state, forget_flow):
    fm, callback, fsm = forget_flow
    async with ko.owner_key_operation(12):
        task = asyncio.create_task(fm.forget_me_confirm(callback, fsm))
        await _wait_owner_requests(12, 2)
        state.user["blocked_at"] = datetime.utcnow()
    await task
    assert not state.events and state.user is not None and not ko._owner_operations
    fsm.clear.assert_not_awaited()
    callback.answer.assert_awaited_once_with("auth_blocked", show_alert=True)
    callback.message.delete.assert_not_awaited()


async def test_forget_busy_queue_leaves_confirmation_and_profile_intact(state, forget_flow, monkeypatch):
    fm, callback, fsm = forget_flow
    monkeypatch.setattr(ko, "MAX_OWNER_REQUESTS", 1)
    async with ko.owner_key_operation(12):
        await fm.forget_me_confirm(callback, fsm)
        assert ko._owner_operations[12].users == 1
    assert not state.events and state.user is not None and not ko._owner_operations
    fsm.clear.assert_not_awaited()
    callback.answer.assert_awaited_once_with("error_generic", show_alert=True)
    callback.message.delete.assert_not_awaited()


async def test_forget_late_account_lookup_failure_is_closed(state, forget_flow, monkeypatch, caplog):
    fm, callback, fsm = forget_flow
    original = fm.Database.get_user
    calls = 0
    async def get_user(owner):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("synthetic-private-profile")
        return await original(owner)
    monkeypatch.setattr(fm.Database, "get_user", get_user)
    await fm.forget_me_confirm(callback, fsm)
    assert not state.events and state.user is not None and not ko._owner_operations
    fsm.clear.assert_not_awaited()
    callback.answer.assert_awaited_once_with("error_generic", show_alert=True)
    assert "synthetic-private-profile" not in caplog.text


@pytest.mark.parametrize("access_type", ["none", "trial"])
async def test_forget_does_not_require_active_subscription(state, forget_flow, access_type):
    fm, callback, fsm = forget_flow
    state.user.update(access_type=access_type, subscription_expires_at=datetime.utcnow() - timedelta(days=1))
    await fm.forget_me_confirm(callback, fsm)
    assert state.user is None and ("forget_profile", 12) in state.events
    callback.answer.assert_awaited_once_with("profile_deleted", show_alert=True)


async def test_already_forgotten_owner_gets_native_completion_without_mutation(state, forget_flow):
    fm, callback, fsm = forget_flow
    state.user = None
    await fm.forget_me_confirm(callback, fsm)
    assert not state.events and not ko._owner_operations
    callback.answer.assert_awaited_once_with("profile_deleted", show_alert=True)
    fsm.clear.assert_awaited_once()
