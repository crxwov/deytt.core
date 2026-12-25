"""Regression tests for the dependency-free laptop probe."""

import importlib.util
import io
import json
import socket
import subprocess
import threading
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

AGENT_PATH = Path(__file__).parents[2] / "tools" / "external_probe" / "deytt_external_probe.py"
SPEC = importlib.util.spec_from_file_location("external_probe_agent", AGENT_PATH)
assert SPEC and SPEC.loader
external_probe_agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(external_probe_agent)


@pytest.mark.parametrize(("stage", "expected"), [
    ("setup", "локальный туннель"),
    ("handshake", "ответ на рукопожатие"),
    ("https", "внешняя проверка HTTPS"),
])
def test_awg_probe_reports_the_failed_stage_and_removes_config(monkeypatch, tmp_path, stage, expected):
    spec = importlib.util.spec_from_file_location(
        "awg_probe_helper", AGENT_PATH.with_name("awg_probe_helper.py")
    )
    assert spec and spec.loader
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)

    def fail(*args):
        raise RuntimeError("probe failed")

    class TestProfiles:
        def __truediv__(self, _):
            return SimpleNamespace(
                is_file=lambda: True,
                stat=lambda: SimpleNamespace(st_uid=0, st_mode=0o600),
                read_text=lambda **kwargs: "",
            )

    monkeypatch.setattr(helper, "PROFILE_DIR", TestProfiles())
    monkeypatch.setattr(helper, "BACKEND_FILE", tmp_path / "backend")
    monkeypatch.setattr(helper, "RUN_DIR", tmp_path)
    monkeypatch.setattr(helper, "open", lambda *a, **k: io.StringIO("1"), raising=False)
    monkeypatch.setattr(helper.shutil, "which", lambda binary: binary)
    monkeypatch.setattr(helper, "run", lambda args, **k: subprocess.CompletedProcess(args, 0))
    monkeypatch.setattr(helper, "parse_profile", lambda _: ({"address": "10.8.0.2/32"}, {}))
    monkeypatch.setattr(helper, "resolve_endpoint", lambda _: ["192.0.2.1"])
    monkeypatch.setattr(helper, "setup_namespace", fail if stage == "setup" else lambda *a: None)
    monkeypatch.setattr(helper, "allow_forward", lambda: True)
    monkeypatch.setattr(helper, "revoke_forward", lambda: None)
    monkeypatch.setattr(helper, "wait_handshake", lambda *a: stage != "handshake")
    monkeypatch.setattr(helper, "https_inside", fail)

    status, detail = helper.probe("awg15-de")

    assert status == "error"
    assert expected in detail
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("startup_fails", [True, False])
def test_tunnel_error_identifies_failing_stage(monkeypatch, startup_fails):
    def fail(*args):
        raise TimeoutError("probe failed")

    monkeypatch.setattr(external_probe_agent, "MAX_SUBSCRIPTION_ATTEMPTS", 1)
    monkeypatch.setattr(external_probe_agent, "_binary_path", lambda _: __file__)
    monkeypatch.setattr(external_probe_agent.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(external_probe_agent, "_wait_proxy", fail if startup_fails else lambda *a: None)
    monkeypatch.setattr(external_probe_agent, "_external_https", fail)

    result = external_probe_agent.probe_subscription_target(
        {"id": "hysteria"}, "hysteria2://test@example.test:8443"
    )
    expected = (
        external_probe_agent.TUNNEL_START_FAILURE if startup_fails
        else external_probe_agent.TUNNEL_HTTPS_FAILURE
    )
    assert result["status"] == "error"
    assert result["detail"] == expected


def test_concurrent_local_port_leases_are_unique(monkeypatch):
    candidates = iter(
        candidate
        for port in range(20_000, 20_020)
        for candidate in (port, port)
    )
    monkeypatch.setattr(
        external_probe_agent, "_free_local_port", lambda: next(candidates),
    )
    with ExitStack() as stack:
        ports = [
            stack.enter_context(external_probe_agent._leased_local_port())
            for _ in range(16)
        ]

    assert len(ports) == len(set(ports))
    assert external_probe_agent._LEASED_LOCAL_PORTS == set()


def test_tcp_probe_tries_ipv4_after_unusable_ipv6(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        original_getaddrinfo = external_probe_agent.socket.getaddrinfo

        def fake_getaddrinfo(host, target_port, *args, **kwargs):
            ipv4 = original_getaddrinfo("127.0.0.1", target_port, *args, **kwargs)
            ipv6 = (socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("::1", target_port, 0, 0))
            return [ipv6, *ipv4]

        monkeypatch.setattr(external_probe_agent.socket, "getaddrinfo", fake_getaddrinfo)
        result = external_probe_agent.probe_tcp(
            {"id": "fallback", "host": "probe.invalid", "port": port}, tls=False
        )

    assert result["status"] == "ok"


def test_subscription_parser_and_vless_config_use_published_profile():
    text = (
        "# metadata\n"
        "vless://11111111-1111-1111-1111-111111111111@auto.test:443?"
        "type=xhttp&security=tls&sni=auto.test&path=%2Fapi%2Fstream&mode=auto"
        "#%F0%9F%87%AA%F0%9F%87%BA%20%D0%B0%D0%B2%D1%82%D0%BE%D0%BF%D0%BE%D0%B4%D0%B1%D0%BE%D1%80\n"
    )
    profiles = external_probe_agent.parse_subscription(text)
    uri = profiles["🇪🇺 автоподбор"]
    parsed = external_probe_agent.urlsplit(uri)
    config = external_probe_agent._xray_config(parsed, 19001)
    assert config["outbounds"][0]["protocol"] == "vless"
    assert config["outbounds"][0]["streamSettings"]["network"] == "xhttp"
    assert config["outbounds"][0]["streamSettings"]["xhttpSettings"]["path"] == "/api/stream"


def test_vless_target_matches_published_transport_by_region():
    profiles = {
        "🇪🇺 автоподбор • xhttp": "vless://auto.example:443",
        "🇳🇱 [🛰️]  nl • xhttp (stable)": "vless://nl.example:443",
        "🇩🇪 [🛰️]  de • xhttp (stable)": "vless://de.example:443",
    }

    assert external_probe_agent.subscription_uri_for_target(
        {
            "id": "primary-vless",
            "profile": "🇳🇱 [🛰️]  nl • reality (stable)",
        },
        profiles,
    ) == profiles["🇳🇱 [🛰️]  nl • xhttp (stable)"]
    assert external_probe_agent.subscription_uri_for_target(
        {"id": "auto-vless", "profile": "🇪🇺 автоподбор • reality"}, profiles
    ) == profiles["🇪🇺 автоподбор • xhttp"]
    assert external_probe_agent.subscription_uri_for_target(
        {
            "id": "edge-2-vless",
            "profile": "🇷🇺 [⚡]  ru • ws (speed)",
        },
        profiles,
    ) is None

    ambiguous = {**profiles, "🇳🇱 [⚡] nl • xhttp (speed)": "vless://second.example:443"}
    assert external_probe_agent.subscription_uri_for_target(
        {
            "id": "primary-vless",
            "profile": "🇳🇱 [🛰️]  nl • reality (stable)",
        },
        ambiguous,
    ) is None


def test_probe_worker_count_bounds_local_tunnel_concurrency():
    assert external_probe_agent.probe_worker_count(1) == 1
    assert external_probe_agent.probe_worker_count(4) == 4
    assert external_probe_agent.probe_worker_count(14) == 6
    assert external_probe_agent.probe_worker_count(17) == 6


def test_main_reports_completed_failures_before_a_slow_tunnel_finishes(monkeypatch):
    """One blocked endpoint cannot serialize the fleet or hold back its reports."""
    slow_started = threading.Event()
    fast_reported = threading.Event()
    reports = []
    targets = [
        {"id": name, "profile": name}
        for name in ("slow", "fast-error", "fast-one", "fast-two", "fast-three")
    ]

    class CycleCompleted(Exception):
        pass

    def fake_request_json(url, token, payload=None):
        if payload is None:
            return {"targets": targets, "subscription_url": "https://example.test/sub"}
        reports.append(payload)
        if payload["results"][0]["id"] == "fast-error":
            fast_reported.set()
        return {"accepted": len(payload["results"])}

    def fake_probe(target, uri):
        if target["id"] == "slow":
            slow_started.set()
            assert fast_reported.wait(2), "completed target waited for a slow tunnel"
        else:
            assert slow_started.wait(2)
        return {
            "id": target["id"],
            "status": "error" if target["id"] == "fast-error" else "ok",
            "latency_ms": None,
            "detail": "real failure" if target["id"] == "fast-error" else "HTTPS 204",
        }

    def finish_cycle(_):
        raise CycleCompleted

    monkeypatch.setattr(external_probe_agent, "load_env", lambda _: {
        "PROBE_BASE_URL": "https://example.test", "PROBE_TOKEN": "test-token",
    })
    monkeypatch.setattr(external_probe_agent, "request_json", fake_request_json)
    monkeypatch.setattr(external_probe_agent, "request_text", lambda _: "subscription")
    monkeypatch.setattr(external_probe_agent, "parse_subscription", lambda _: {
        target["profile"]: "test-uri" for target in targets
    })
    monkeypatch.setattr(external_probe_agent, "probe_target", fake_probe)
    monkeypatch.setattr(external_probe_agent.time, "sleep", finish_cycle)
    with pytest.raises(CycleCompleted):
        external_probe_agent.main()

    assert len(reports) == len(targets)
    assert all(len(report["results"]) == 1 for report in reports)
    assert [report["sequence"] for report in reports] == list(range(1, 6))
    results = [report["results"][0] for report in reports]
    assert {result["id"] for result in results} == {target["id"] for target in targets}
    failure = next(result for result in results if result["id"] == "fast-error")
    assert failure["status"] == "error"
    assert failure["detail"] == "real failure"
    assert next(i for i, result in enumerate(results) if result["id"] == "fast-error") < next(
        i for i, result in enumerate(results) if result["id"] == "slow"
    )


def test_trojan_and_hysteria_configs_keep_uri_transport_parameters():
    trojan = external_probe_agent.urlsplit(
        "trojan://password@example.test:443?type=ws&security=tls&sni=example.test"
        "&host=example.test&path=%2Fsocket&alpn=http%2F1.1#Trojan"
    )
    trojan_config = external_probe_agent._trojan_config(trojan, 19002)
    assert trojan_config["outbounds"][0]["streamSettings"]["wsSettings"]["path"] == "/socket"

    hysteria = external_probe_agent.urlsplit(
        "hy2://secret@example.test:443?sni=example.test&insecure=1"
        "&pinSHA256=AA%3ABB&obfs=salamander&obfs-password=mask#Hysteria"
    )
    hysteria_config = external_probe_agent._hysteria_config(hysteria, 19003)
    assert hysteria_config["server"] == "example.test:443"
    assert hysteria_config["tls"]["pinSHA256"] == "AA:BB"
    assert hysteria_config["obfs"]["salamander"]["password"] == "mask"


def test_hysteria_probe_uses_published_port_hopping():
    profile = external_probe_agent.urlsplit(
        "hy2://secret@[2001:db8::1]:8443?port=8443%2C20000-50000&mportHopInt=45"
    )

    config = external_probe_agent._hysteria_config(profile, 19003)

    assert config["server"] == "[2001:db8::1]:8443,20000-50000"
    assert config["transport"]["udp"]["hopInterval"] == "45s"


def test_agent_retries_transient_network_reset(monkeypatch):
    attempts = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"ok": True}).encode()

    def fake_urlopen(*args, **kwargs):
        attempts.append(1)
        if len(attempts) < 3:
            raise URLError(ConnectionResetError("reset"))
        return Response()

    monkeypatch.setattr(external_probe_agent, "urlopen", fake_urlopen)
    monkeypatch.setattr(external_probe_agent.time, "sleep", lambda _: None)
    assert external_probe_agent.request_json("https://example.test/config", "token") == {"ok": True}
    assert len(attempts) == 3


def test_report_probe_batch_is_partial_and_sequence_monotonic(monkeypatch):
    reports = []

    def fake_request_json(url, token, payload):
        reports.append((url, token, payload))
        return {"accepted": len(payload["results"])}

    monkeypatch.setattr(external_probe_agent, "request_json", fake_request_json)
    first = external_probe_agent.report_probe_batch(
        "https://example.test", "token", "agent", 0, [{"id": "one"}, {"id": "two"}]
    )
    second = external_probe_agent.report_probe_batch(
        "https://example.test", "token", "agent", first, [{"id": "three"}]
    )

    assert second == 2
    assert [payload["sequence"] for _, _, payload in reports] == [1, 2]
    assert [len(payload["results"]) for _, _, payload in reports] == [2, 1]
    assert all(payload["agent_id"] == "agent" for _, _, payload in reports)


def test_report_probe_batch_advances_after_http_failure(monkeypatch):
    def fail_request_json(*args, **kwargs):
        raise HTTPError("https://example.test/report", 503, "busy", {}, None)

    monkeypatch.setattr(external_probe_agent, "request_json", fail_request_json)

    assert external_probe_agent.report_probe_batch(
        "https://example.test", "token", "agent", 7, [{"id": "one"}]
    ) == 8
