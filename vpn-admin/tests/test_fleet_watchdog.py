"""Tests for Fleet Error Watchdog and Telegram Incident Alerts."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.scripts.fleet_watchdog import (
    _truncate_logs,
    inspect_node,
    load_state,
    run_watchdog_cycle,
    save_state,
    send_telegram_message,
)
from app.scripts import fleet_watchdog


@pytest.mark.asyncio
async def test_inspect_node_retries_transient_ssh_failure():
    first = MagicMock(returncode=255)
    first.communicate = AsyncMock(return_value=(b"", b"Connection timed out"))
    second = MagicMock(returncode=0)
    second.communicate = AsyncMock(return_value=(
        json.dumps({"failed_units": []}).encode(), b""
    ))
    node = {"id": "test", "mode": "ssh", "port": 2200, "user": "u", "host": "h"}

    with patch("app.scripts.fleet_watchdog.asyncio.create_subprocess_exec", side_effect=[first, second]) as run:
        result = await inspect_node(node)

    assert run.await_count == 2
    assert result == {"node": node, "unreachable": False, "data": {"failed_units": []}}


@pytest.mark.asyncio
async def test_inspect_node_applies_proxy_command_and_proxy_jump():
    mock_proc = MagicMock(returncode=0)
    mock_proc.communicate = AsyncMock(return_value=(
        json.dumps({"failed_units": []}).encode(), b""
    ))

    # Test ProxyCommand
    node_cmd = {
        "id": "worker", "mode": "ssh", "port": 2200, "user": "deploy", "host": "203.0.113.30",
        "proxy_command": "ssh -o AddressFamily=inet6 -i /k -p 22 -W %h:%p root@ru",
    }
    with patch("app.scripts.fleet_watchdog.asyncio.create_subprocess_exec", return_value=mock_proc) as run:
        res = await inspect_node(node_cmd)
        assert res["unreachable"] is False
        exec_args = run.call_args[0]
        assert "-o" in exec_args
        assert f"ProxyCommand={node_cmd['proxy_command']}" in exec_args

    # Test ProxyJump fallback
    node_jump = {
        "id": "worker", "mode": "ssh", "port": 2200, "user": "deploy", "host": "203.0.113.30",
        "proxy_jump": "ru.deytt.space",
    }
    with patch("app.scripts.fleet_watchdog.asyncio.create_subprocess_exec", return_value=mock_proc) as run:
        res = await inspect_node(node_jump)
        assert res["unreachable"] is False
        exec_args = run.call_args[0]
        assert "-J" in exec_args
        assert "ru.deytt.space" in exec_args


@pytest.mark.asyncio
async def test_inspect_node_kills_and_reaps_timed_out_ssh_children():
    children = [MagicMock(returncode=None), MagicMock(returncode=None)]
    for child in children:
        child.communicate = AsyncMock()
        child.wait = AsyncMock(return_value=-9)

    async def timeout(awaitable, timeout):
        awaitable.close()
        raise asyncio.TimeoutError

    node = {"id": "test", "mode": "ssh", "port": 2200, "user": "u", "host": "h"}
    with patch("app.scripts.fleet_watchdog.asyncio.create_subprocess_exec", side_effect=children), \
         patch("app.scripts.fleet_watchdog.asyncio.wait_for", side_effect=timeout):
        result = await inspect_node(node)

    assert result["unreachable"] is True
    assert result["error"] == "timeout (8s expired)"
    for child in children:
        child.kill.assert_called_once_with()
        child.wait.assert_awaited_once_with()


def test_truncate_logs():
    assert _truncate_logs("") == "лог пуст"
    assert _truncate_logs("short log") == "short log"
    long_log = "a" * 2000
    truncated = _truncate_logs(long_log, max_chars=100)
    assert len(truncated) <= 105
    assert truncated.startswith("...\n")


def test_state_persistence(tmp_path: Path):
    state_file = tmp_path / "state.json"
    assert load_state(state_file) == {}

    initial = {"node1:failed:foo": {"summary": "Service failed", "last_alert": 100}}
    save_state(state_file, initial)
    loaded = load_state(state_file)
    assert loaded == initial


def test_watchdog_does_not_fall_back_to_a_bundled_bot_token(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.delenv("SUPPORT_GROUP_ID", raising=False)
    monkeypatch.setattr(Path, "is_file", lambda _path: False)

    token, chat_id = fleet_watchdog.load_env_credentials()

    assert token == ""
    assert chat_id == fleet_watchdog.DEFAULT_CHAT_ID


@pytest.mark.asyncio
async def test_watchdog_cycle_alert_and_recovery(tmp_path: Path):
    state_file = tmp_path / "watchdog_state.json"
    sent_messages = []

    def mock_send(token, chat_id, text):
        sent_messages.append(text)
        return True

    # Current results mapping
    current_results = {
        "nl": {
            "node": {"id": "nl", "name": "NL", "flag": "🇳🇱", "mode": "local"},
            "unreachable": False,
            "data": {"failed_units": [], "inactive_services": {}, "failed_containers": {}, "disk_pct": 50, "logs": {}},
        },
        "de": {
            "node": {"id": "de", "name": "Edge node DE (node-2)", "flag": "🇩🇪", "mode": "ssh"},
            "unreachable": False,
            "data": {
                "failed_units": ["xray.service"],
                "inactive_services": {},
                "failed_containers": {},
                "disk_pct": 40,
                "logs": {"xray.service": "FATAL: cannot bind 443"},
            },
        },
    }

    async def mock_inspect(node):
        return current_results[node["id"]]

    with patch("app.scripts.fleet_watchdog.NODES", [r["node"] for r in current_results.values()]), \
         patch("app.scripts.fleet_watchdog.inspect_node", side_effect=mock_inspect), \
         patch("app.scripts.fleet_watchdog.check_central_xray_sync", return_value=None), \
         patch("app.scripts.fleet_watchdog.send_telegram_message", side_effect=mock_send):

        # 1. First cycle: simulate a failed unit on Germany
        res1 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res1["active_issues"] == 1
        assert res1["alerts_dispatched"] == 1
        assert len(sent_messages) == 1
        assert "🔴 <b>[СБОЙ] 🇩🇪 Edge node DE (node-2)</b>" in sent_messages[0]
        assert "xray.service" in sent_messages[0]
        assert "FATAL: cannot bind 443" in sent_messages[0]

        # Verify state file saved the incident
        state = load_state(state_file)
        assert "de:failed:xray.service" in state

        # 2. Second cycle with same issue: should NOT resend alert (throttled)
        res2 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res2["active_issues"] == 1
        assert res2["alerts_dispatched"] == 0
        assert len(sent_messages) == 1  # No new message

        # 3. Third cycle: Germany recovers
        current_results["de"]["data"]["failed_units"] = []
        res3 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res3["active_issues"] == 0
        assert res3["recoveries_dispatched"] == 1
        assert len(sent_messages) == 2
        assert "🟢 <b>[ВОССТАНОВЛЕНО] 🇩🇪 Edge node DE (node-2)</b>" in sent_messages[1]

        # Verify state file is clean
        assert load_state(state_file) == {}


@pytest.mark.asyncio
async def test_watchdog_unreachable_and_disk_full(tmp_path: Path):
    state_file = tmp_path / "watchdog_state.json"
    sent_messages = []

    def mock_send(token, chat_id, text):
        sent_messages.append(text)
        return True

    mock_results = {
        "ru": {
            "node": {"id": "ru", "name": "Ingress node RU (node-3)", "flag": "🇷🇺", "mode": "ssh"},
            "unreachable": True,
            "error": "Connection timed out",
        },
        "fl": {
            "node": {"id": "fl", "name": "Edge node FI (node-4)", "flag": "🇫🇮", "mode": "ssh"},
            "unreachable": False,
            "data": {"failed_units": [], "inactive_services": {}, "failed_containers": {}, "disk_pct": 95, "logs": {}},
        },
    }

    async def mock_inspect(node):
        return mock_results[node["id"]]

    with patch("app.scripts.fleet_watchdog.NODES", [r["node"] for r in mock_results.values()]), \
         patch("app.scripts.fleet_watchdog.inspect_node", side_effect=mock_inspect), \
         patch("app.scripts.fleet_watchdog.check_central_xray_sync", return_value=None), \
         patch("app.scripts.fleet_watchdog.send_telegram_message", side_effect=mock_send):

        # Cycle 1: Disk full alerts immediately; unreachable is pending confirmation
        res1 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res1["active_issues"] == 2
        assert res1["alerts_dispatched"] == 1
        assert any("Дисковое пространство почти исчерпано" in m for m in sent_messages)
        assert not any("Узел недоступен по сети" in m for m in sent_messages)

        # Cycle 2: Unreachable confirmed across 2 consecutive cycles -> alerts
        res2 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res2["active_issues"] == 2
        assert res2["alerts_dispatched"] == 1
        assert any("Узел недоступен по сети" in m for m in sent_messages)


@pytest.mark.asyncio
async def test_unreachable_node_preserves_internal_issues_and_prevents_ping_pong(tmp_path: Path):
    """Verify that when a node with a failed service goes unreachable, the service failure

    is NOT falsely marked as recovered, preventing the infinite alert/recovery ping-pong loop.
    """
    state_file = tmp_path / "watchdog_state.json"
    sent_messages = []

    def mock_send(token, chat_id, text):
        sent_messages.append(text)
        return True

    node_data = {
        "node": {"id": "worker", "name": "Worker node", "flag": "🎵", "mode": "ssh"},
        "unreachable": False,
        "data": {
            "failed_units": ["worker-catalog.service"],
            "inactive_services": {},
            "failed_containers": {},
            "disk_pct": 40,
            "logs": {"worker-catalog.service": "Exit code 1"},
        },
    }

    async def mock_inspect(node):
        return node_data

    with patch("app.scripts.fleet_watchdog.NODES", [node_data["node"]]), \
         patch("app.scripts.fleet_watchdog.inspect_node", side_effect=mock_inspect), \
         patch("app.scripts.fleet_watchdog.check_central_xray_sync", return_value=None), \
         patch("app.scripts.fleet_watchdog.send_telegram_message", side_effect=mock_send):

        # 1. Cycle 1: worker-catalog fails on reachable node
        res1 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res1["alerts_dispatched"] == 1
        assert "worker-catalog.service" in sent_messages[-1]
        assert "🔴 <b>[СБОЙ] 🎵 Worker node</b>" in sent_messages[-1]

        # 2. Cycle 2: Transient network drop (worker unreachable)
        node_data["unreachable"] = True
        node_data["error"] = "ssh: Connection timed out"
        res2 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)

        # CRUCIAL: worker-catalog.service MUST NOT be marked recovered!
        assert res2["recoveries_dispatched"] == 0
        state = load_state(state_file)
        assert "worker:failed:worker-catalog.service" in state

        # 3. Cycle 3: worker recovers its network connection, but worker-catalog is still failed in systemd
        node_data["unreachable"] = False
        res3 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)

        # CRUCIAL: worker-catalog.service was preserved in state, so it MUST NOT re-alert!
        assert res3["alerts_dispatched"] == 0
        assert res3["recoveries_dispatched"] == 0


@pytest.mark.asyncio
async def test_unreachable_transient_blip_silent_recovery(tmp_path: Path):
    """Verify that a single-cycle unreachable glitch does not dispatch any Telegram messages."""
    state_file = tmp_path / "watchdog_state.json"
    sent_messages = []

    def mock_send(token, chat_id, text):
        sent_messages.append(text)
        return True

    node_data = {
        "node": {"id": "fl", "name": "Edge node FI (node-4)", "flag": "🇫🇮", "mode": "ssh"},
        "unreachable": True,
        "error": "Connection timed out",
    }

    async def mock_inspect(node):
        return node_data

    with patch("app.scripts.fleet_watchdog.NODES", [node_data["node"]]), \
         patch("app.scripts.fleet_watchdog.inspect_node", side_effect=mock_inspect), \
         patch("app.scripts.fleet_watchdog.check_central_xray_sync", return_value=None), \
         patch("app.scripts.fleet_watchdog.send_telegram_message", side_effect=mock_send):

        # Cycle 1: Transient 1-minute drop -> no alert sent
        res1 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res1["alerts_dispatched"] == 0
        assert len(sent_messages) == 0

        # Cycle 2: Immediately recovers -> silent recovery, no message
        node_data["unreachable"] = False
        node_data["data"] = {"failed_units": [], "inactive_services": {}, "failed_containers": {}, "disk_pct": 50, "logs": {}}
        res2 = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res2["recoveries_dispatched"] == 0
        assert len(sent_messages) == 0
        assert load_state(state_file) == {}


@pytest.mark.asyncio
async def test_core_services_does_not_duplicate_failed_units(tmp_path: Path):
    """Verify that when a core service fails, it is not reported twice (in failed_units and inactive_services)."""
    state_file = tmp_path / "watchdog_state.json"
    sent_messages = []

    def mock_send(token, chat_id, text):
        sent_messages.append(text)
        return True

    mock_result = {
        "node": {"id": "nl", "name": "Netherlands", "flag": "🇳🇱", "mode": "local"},
        "unreachable": False,
        "data": {
            "failed_units": ["xray.service"],
            "inactive_services": {"xray.service": "failed"},
            "failed_containers": {},
            "disk_pct": 50,
            "logs": {"xray.service": "Crash"},
        },
    }

    with patch("app.scripts.fleet_watchdog.NODES", [mock_result["node"]]), \
         patch("app.scripts.fleet_watchdog.inspect_node", return_value=mock_result), \
         patch("app.scripts.fleet_watchdog.check_central_xray_sync", return_value=None), \
         patch("app.scripts.fleet_watchdog.send_telegram_message", side_effect=mock_send):

        res = await run_watchdog_cycle("token", "123", state_file, dry_run=False)
        assert res["active_issues"] == 1
        assert res["alerts_dispatched"] == 1
        assert len(sent_messages) == 1


@pytest.mark.asyncio
async def test_jump_host_unreachable_suppresses_cascade_alert(tmp_path):
    """When a jump host (ru) fails, dependent node (worker) should not emit cascade alert."""
    state_file = tmp_path / "state.json"
    sent_messages = []

    def mock_send(token, chat_id, text):
        sent_messages.append(text)
        return True

    jump_node = {"id": "ru", "name": "Ingress node RU (node-3)", "flag": "🇷🇺", "mode": "ssh"}
    dependent_node = {
        "id": "worker",
        "name": "Worker node",
        "flag": "🎵",
        "mode": "ssh",
        "jump_node_id": "ru",
    }

    mock_results = {
        "ru": {"node": jump_node, "unreachable": True, "error": "timeout (8s expired)"},
        "worker": {"node": dependent_node, "unreachable": True, "error": "connection timed out via jump"},
    }

    async def mock_inspect(node):
        return mock_results[node["id"]]

    with patch("app.scripts.fleet_watchdog.NODES", [jump_node, dependent_node]), \
         patch("app.scripts.fleet_watchdog.inspect_node", side_effect=mock_inspect), \
         patch("app.scripts.fleet_watchdog.check_central_xray_sync", return_value=None), \
         patch("app.scripts.fleet_watchdog.send_telegram_message", side_effect=mock_send):

        res = await run_watchdog_cycle(
            "token", "123", state_file, dry_run=False, unreachable_confirmation_cycles=1
        )
        # Only the jump host (ru) should be counted as active issue; worker cascade is suppressed
        assert res["active_issues"] == 1
        assert res["alerts_dispatched"] == 1
        assert len(sent_messages) == 1
        assert "Ingress node RU (node-3)" in sent_messages[0]
        assert "Worker" not in sent_messages[0]



