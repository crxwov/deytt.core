"""Exercise the monitor's Telegram incident lifecycle without network access."""

import importlib.util
import json
from pathlib import Path

import pytest


def load_alerts(monkeypatch):
    directory = Path(__file__).parents[2] / "tools" / "external_probe"
    monkeypatch.syspath_prepend(str(directory))
    spec = importlib.util.spec_from_file_location("vpn_alerts", directory / "vpn_alerts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def row(minute, status="error", detail="таймаут внешнего HTTPS / блокировка"):
    return {
        "id": "edge-2-trojan",
        "kind": "subscription",
        "profile": "ru • trojan",
        "label": "ru • trojan",
        "state": status,
        "detail": detail,
        "observed_at": f"2026-12-03T09:{minute:02}:00+00:00",
    }


PROFILE = "trojan://fake@tr-ru.deytt.space:443#ru%20%E2%80%A2%20trojan"


def test_sends_once_and_retries_delivery_then_sends_recovery(monkeypatch, tmp_path):
    alerts = load_alerts(monkeypatch)
    monkeypatch.setenv("EXTERNAL_PROBE_TOKEN", "test")
    monkeypatch.setattr(alerts, "request_text", lambda *args: PROFILE)
    ip = "8.8.8.8"
    monkeypatch.setattr(alerts.socket, "getaddrinfo", lambda *args: [(0, 0, 0, "", (ip, 0))])
    current = row(0)
    monkeypatch.setattr(alerts, "request_json", lambda url, _: (
        {"rows": [current]} if url.endswith("/status") else {"subscription_url": "https://deytt.space/sub/token/test"}
    ))
    path = tmp_path / "state.json"
    messages = []
    for minute in range(15):
        current = row(minute)
        alerts.run(path, messages.append)
    alerts.run(path, messages.append)  # duplicate timestamp is ignored
    assert not messages
    current = row(15, detail=alerts.TUNNEL_START_FAILURE)

    def fail(_):
        raise OSError("Telegram temporarily unavailable")

    with pytest.raises(OSError):
        alerts.run(path, fail)
    assert not json.loads(path.read_text())["edge-2-trojan"]["notified"]
    alerts.run(path, messages.append)
    current = row(16, detail=alerts.TUNNEL_HTTPS_FAILURE)
    alerts.run(path, messages.append)
    assert len(messages) == 1 and "ru • trojan" in messages[0] and "8.8.8.8" in messages[0]
    current = row(17, "stale")
    alerts.run(path, messages.append)
    assert len(messages) == 1
    ip = "1.1.1.1"
    current = row(18)
    alerts.run(path, messages.append)
    current = row(19, "ok")
    alerts.run(path, messages.append)
    assert "восстановился" in messages[1] and "1.1.1.1" in messages[1]
    assert json.loads(path.read_text()) == {}


def test_dns_changes_and_non_network_errors_restart_confirmation(monkeypatch):
    alerts = load_alerts(monkeypatch)
    state = {}
    profiles = alerts.parse_subscription(PROFILE)
    current_ips = ["8.8.8.8"]
    assert not alerts.events_for([row(0)], state, profiles, lambda _: current_ips)
    current_ips = ["1.1.1.1"]
    assert not alerts.events_for([row(1)], state, profiles, lambda _: current_ips)
    assert not alerts.events_for([row(2, detail="invalid protocol profile")], state, profiles, lambda _: current_ips)
    assert not alerts.events_for([row(3)], state, profiles, lambda _: current_ips)
    assert not alerts.events_for([row(8)], state, profiles, lambda _: current_ips)
    for minute in range(9, 23):
        assert not alerts.events_for([row(minute)], state, profiles, lambda _: current_ips)
    [(key, status, message, _)] = alerts.events_for([row(23)], state, profiles, lambda _: current_ips)
    assert key == "edge-2-trojan" and status == "error" and "1.1.1.1" in message


def test_transient_outage_below_window_emits_no_alert_or_recovery(monkeypatch):
    alerts = load_alerts(monkeypatch)
    state = {}
    profiles = alerts.parse_subscription(PROFILE)
    for minute in range(15):
        assert not alerts.events_for([row(minute)], state, profiles, lambda _: ["8.8.8.8"])
    assert not alerts.events_for([row(15, "ok")], state, profiles, lambda _: ["8.8.8.8"])
    assert state == {}


def test_legacy_state_without_started_upgrades_cleanly(monkeypatch):
    alerts = load_alerts(monkeypatch)
    profiles = alerts.parse_subscription(PROFILE)
    state = {
        "edge-2-trojan": {
            "observed": "2026-12-03T09:14:00+00:00",
            "entrypoint": ["tr-ru.deytt.space", 443, ["8.8.8.8"]],
            "count": 2,
            "notified": None,
        }
    }
    assert not alerts.events_for([row(15)], state, profiles, lambda _: ["8.8.8.8"])
    assert state["edge-2-trojan"]["started"] == "2026-12-03T09:14:00+00:00"
