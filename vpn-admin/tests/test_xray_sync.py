"""Тесты конфигурации Xray-реплик."""

import json
import os
from copy import deepcopy
import re
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import settings
from app.edge_registry import happ_nodes
from app.scripts.register_edge_node import update_edge_lists, write_text_atomically
from app.scripts.sync_xray_clients import (
    _host_xray_config_access_command,
    _install_local_xray_config,
    _prepare_replica_config,
    _merge_replica_local_egress,
    _replica_local_egress_command,
    _replica_carries_auto_pick_reality,
    _replica_supports_auto_pick,
    apply_reality_target_override,
    enable_xray_user_stats,
    ensure_auto_pick_reality_inbound,
    ensure_reality_bridge_inbound,
    ensure_vless_tcp_tls_inbound,
    ensure_vless_ws_inbound,
    get_xray_replicas,
    strip_auto_pick_reality_inbound,
    sync_xray_replica,
    xray_config_error,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
STREAM_CONF = REPO_ROOT / "server-configs" / "nginx" / "stream-auto-pick.conf"


@pytest.mark.parametrize("configured", [None, 900])
def test_xray_sync_sets_idle_timeout_without_overriding_policy(configured):
    level = {} if configured is None else {"connIdle": configured}
    config = {"policy": {"levels": {"0": level}}}

    assert enable_xray_user_stats(config)
    assert level["connIdle"] == (1800 if configured is None else configured)
    assert not enable_xray_user_stats(config)


@pytest.fixture(autouse=True)
def isolate_xray_config_path(monkeypatch, tmp_path):
    # Unit tests must never read a server's live config or its private keys.
    # Tests needing a config replace this nonexistent path with their fixture.
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients.XRAY_CONFIG_PATH",
        tmp_path / "isolated-xray-config.json",
    )


@pytest.mark.parametrize("ensure", [
    ensure_auto_pick_reality_inbound,
    ensure_reality_bridge_inbound,
    ensure_vless_tcp_tls_inbound,
    ensure_vless_ws_inbound,
])
@pytest.mark.parametrize("sniffing", [
    {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True, "domainsExcluded": ["private.example.test"]},
    {"enabled": False, "metadataOnly": True},
])
def test_managed_inbound_sync_preserves_operator_sniffing(monkeypatch, ensure, sniffing):
    _configure_auto_pick_reality(monkeypatch)
    monkeypatch.setattr(settings, "vless_reality_port", 8443)
    monkeypatch.setattr(settings, "vless_reality_target", "mask.example.test:443")
    monkeypatch.setattr(settings, "vless_reality_server_name", "mask.example.test")
    monkeypatch.setattr(settings, "vless_reality_private_key", "private-test-key")
    monkeypatch.setattr(settings, "vless_reality_public_key", "public-test-key")
    monkeypatch.setattr(settings, "vless_reality_short_id", "0123456789abcdef")
    config = {"inbounds": []}
    old_client = {"id": "old-client", "email": "service@example.test"}
    new_client = {"id": "new-client", "email": "service@example.test"}
    argument = lambda client: client if ensure is ensure_reality_bridge_inbound else [client]
    assert ensure(config, argument(old_client)) is True
    inbound = config["inbounds"][0]
    assert "sniffing" not in inbound
    inbound["sniffing"] = deepcopy(sniffing)
    before = deepcopy(inbound)
    assert ensure(config, argument(old_client)) is False
    assert inbound == before
    assert ensure(config, argument(new_client)) is True
    assert inbound["settings"]["clients"][0]["id"] == "new-client"
    assert inbound["sniffing"] == sniffing
    assert ensure(config, argument(new_client)) is False


def _google_egress_fixture(identity):
    return {
        "inbounds": [
            {"tag": "users", "protocol": "vless", "port": 20443, "listen": "127.0.0.1",
             "settings": {"clients": [{"id": identity}]},
             "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True}},
            {"tag": "gemini-de-socks", "listen": "127.0.0.1", "port": 10869, "protocol": "socks",
             "settings": {"auth": "noauth", "udp": True, "ip": "127.0.0.1"}},
        ],
        "outbounds": [{"tag": "direct", "protocol": "freedom"},
            {"tag": "gemini-de-egress", "protocol": "vless", "settings": {"private-identity": identity}}],
        "routing": {"domainStrategy": "AsIs", "rules": [
            {"type": "field", "inboundTag": ["gemini-de-socks"], "outboundTag": "gemini-de-egress"},
            {"type": "field", "domain": ["domain:" + x for x in (
                "google.com", "googleapis.com", "gstatic.com", "googleusercontent.com", "ggpht.com", "google.dev", "googletagmanager.com", "google-analytics.com", "g.co", "goo.gle", "deepmind.google", "ai.google", "about.google", "googlemail.com", "googleadservices.com", "recaptcha.net")],
             "outboundTag": "gemini-de-egress"},
            {"type": "field", "ip": ["geoip:private"], "outboundTag": "direct"},
        ]},
    }


def test_de_replica_without_local_egress_does_not_inherit_central_loop():
    central = _google_egress_fixture("central-private-identity")
    de = {"inbounds": [dict(central["inbounds"][0])]}
    de["inbounds"][0].pop("sniffing")
    result = _merge_replica_local_egress(central, de)
    assert result["outbounds"] == [{"tag": "direct", "protocol": "freedom"}]
    assert result["inbounds"] == de["inbounds"]
    assert result["routing"]["rules"] == central["routing"]["rules"][2:]
    assert "sniffing" not in result["inbounds"][0]


def test_fi_replica_preserves_own_bundle_and_sniff_while_clients_update():
    central = _google_egress_fixture("central-private-identity")
    fi = _google_egress_fixture("fi-private-identity")
    fi["inbounds"][0]["sniffing"]["domainsExcluded"] = ["private.example.test"]
    before = deepcopy(fi), deepcopy(central)
    result = _merge_replica_local_egress(central, fi)
    assert result["outbounds"][-1] == fi["outbounds"][-1]
    assert result["inbounds"][0]["settings"] == central["inbounds"][0]["settings"]
    assert result["inbounds"][0]["sniffing"] == fi["inbounds"][0]["sniffing"]
    assert result["inbounds"][1] == fi["inbounds"][1]
    assert result["routing"]["rules"][0] == fi["routing"]["rules"][0]
    assert len(result["routing"]["rules"][1]["domain"]) == 16
    assert result["routing"]["rules"][2:] == fi["routing"]["rules"][2:]
    assert (fi, central) == before
    assert _merge_replica_local_egress(result, fi) == result


@pytest.mark.parametrize("missing", ["outbounds", "inbounds", "rules"])
def test_incomplete_local_managed_bundle_fails_closed(missing):
    fi = _google_egress_fixture("fi-private-identity")
    if missing == "rules":
        fi["routing"]["rules"] = fi["routing"]["rules"][2:]
    else:
        fi[missing] = fi[missing][:-1]
    with pytest.raises(ValueError, match="incomplete or conflicting"):
        _merge_replica_local_egress(_google_egress_fixture("central-private-identity"), fi)


def test_pending_inbound_port_range_cannot_shadow_local_socks():
    central = _google_egress_fixture("central-private-identity")
    central["inbounds"].append({"protocol": "socks", "port": "10860-10880", "tag": "unrelated"})
    with pytest.raises(ValueError, match="port conflict"):
        _merge_replica_local_egress(central, _google_egress_fixture("fi-private-identity"))


def test_prepare_every_replica_strips_central_managed_bundle(monkeypatch, tmp_path):
    _disable_reality_bridge(monkeypatch)
    path = tmp_path / "central.json"
    path.write_text(json.dumps(_google_egress_fixture("central-private-identity")))
    monkeypatch.setattr("app.scripts.sync_xray_clients.XRAY_CONFIG_PATH", path)
    source, temporary = _prepare_replica_config()
    try:
        assert temporary is not None and source != path
        result = json.loads(source.read_text())
        assert len(result["outbounds"]) == 1
        assert len(result["inbounds"]) == 1
        assert len(result["routing"]["rules"]) == 1
        assert "sniffing" not in result["inbounds"][0]
        assert "central-private-identity" in path.read_text()
    finally:
        temporary.unlink(missing_ok=True)


@pytest.mark.parametrize("mode", ["replace", "docker", "managed-users"])
def test_only_replacement_replica_modes_merge_local_egress_before_validation(monkeypatch, tmp_path, mode):
    calls = []
    source = tmp_path / "source.json"
    source.write_text("{}")
    monkeypatch.setattr("app.scripts.sync_xray_clients._prepare_replica_config", lambda **_: (source, None))
    monkeypatch.setattr("app.scripts.sync_xray_clients._replica_supports_auto_pick", lambda _: False)
    monkeypatch.setattr("app.scripts.sync_xray_clients._replica_carries_auto_pick_reality", lambda _: False)
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients._config_guard_command",
        lambda path, mode: "config-guard --candidate " + path + " --mode " + mode,
    )
    monkeypatch.setattr(settings, "ru_de_bridge_transport", "xhttp_tls")
    monkeypatch.setattr(settings, "ru_de_bridge_host", "de.example.test")
    monkeypatch.setattr(settings, "ru_de_bridge_sni", "de.example.test")

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    assert sync_xray_replica({"host": "edge.example.test", "user": "root", "mode": mode}) is True
    activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    if mode == "managed-users":
        assert "python3 -c" not in activate
        assert "jq --slurpfile" in activate
    else:
        assert activate.index("python3 -c") < activate.index("config-guard")
        assert "_merge_replica_local_egress" in activate


def test_remote_merge_command_executes_standalone_and_hides_bad_json(monkeypatch, tmp_path):
    live, pending = tmp_path / "live.json", tmp_path / "pending.json"
    fi = _google_egress_fixture("fi-private-identity")
    live.write_text(json.dumps(fi))
    pending.write_text(json.dumps(_google_egress_fixture("central-private-identity")))
    before = live.read_bytes()
    monkeypatch.setattr("app.scripts.sync_xray_clients.XRAY_CONFIG_PATH", live)
    command = shlex.split(_replica_local_egress_command(str(pending)))
    command[0] = sys.executable
    completed = subprocess.run(command, capture_output=True, text=True)
    assert completed.returncode == 0 and live.read_bytes() == before
    assert json.loads(pending.read_text())["outbounds"][-1] == fi["outbounds"][-1]
    pending.write_text('{"private-do-not-print": INVALID')
    completed = subprocess.run(command, capture_output=True, text=True)
    assert completed.returncode != 0
    assert "private-do-not-print" not in completed.stderr + completed.stdout
    assert live.read_bytes() == before


def _direct_google_fixture(identity, strategy="UseIPv6"):
    config = _google_egress_fixture(identity)
    config["inbounds"] = config["inbounds"][:1]
    config["outbounds"][-1] = {"tag": "gemini-direct-ipv6", "protocol": "freedom",
                              "settings": {"domainStrategy": strategy}}
    config["routing"]["rules"] = config["routing"]["rules"][1:]
    config["routing"]["rules"][0]["outboundTag"] = "gemini-direct-ipv6"
    return config


def test_direct_google_central_bundle_never_propagates_to_unconfigured_target():
    central = _direct_google_fixture("central-client")
    result = _merge_replica_local_egress(central, {})
    assert result["outbounds"] == central["outbounds"][:1]
    assert result["routing"]["rules"] == central["routing"]["rules"][1:]
    assert "sniffing" not in result["inbounds"][0]


@pytest.mark.parametrize("strategy", ["UseIPv6", "UseIP", "ForceIPv4"])
def test_direct_google_target_bundle_migrates_to_ipv6_during_client_sync(strategy):
    central = _google_egress_fixture("new-client")
    current = _direct_google_fixture("old-client", strategy)
    before = deepcopy(current), deepcopy(central)
    result = _merge_replica_local_egress(central, current)
    assert len(result["inbounds"]) == 1
    assert result["inbounds"][0]["settings"] == central["inbounds"][0]["settings"]
    assert result["inbounds"][0]["sniffing"] == current["inbounds"][0]["sniffing"]
    assert result["outbounds"][-1] == {
        "tag": "gemini-direct-ipv6", "protocol": "freedom",
        "streamSettings": {"sockopt": {"domainStrategy": "UseIPv6"}},
    }
    assert result["routing"]["rules"][0]["domain"] == [
        "domain:" + domain for domain in (
            "google.com", "googleapis.com", "gstatic.com", "googleusercontent.com", "ggpht.com",
            "google.dev", "googletagmanager.com", "google-analytics.com", "g.co", "goo.gle",
            "deepmind.google", "ai.google", "about.google", "googlemail.com", "googleadservices.com", "recaptcha.net",
        )
    ]
    assert (current, central) == before
    assert _merge_replica_local_egress(result, current) == result


@pytest.mark.parametrize("broken", ["outbound", "rule", "strategy", "mixed", "default"])
def test_direct_google_target_partial_or_conflicting_bundle_fails_closed(broken):
    current = _direct_google_fixture("old-client")
    if broken == "outbound":
        current["outbounds"].pop()
    elif broken == "rule":
        current["routing"]["rules"].pop(0)
    elif broken == "strategy":
        current["outbounds"][-1]["settings"]["domainStrategy"] = "UseIPv4"
    elif broken == "mixed":
        current["outbounds"].append(_google_egress_fixture("other")["outbounds"][-1])
    else:
        current["outbounds"].reverse()
    with pytest.raises(ValueError, match="incomplete or conflicting"):
        _merge_replica_local_egress(_direct_google_fixture("new-client"), current)


def test_direct_google_remote_merge_migrates_outbound(monkeypatch, tmp_path):
    live, pending = tmp_path / "live.json", tmp_path / "pending.json"
    current = _direct_google_fixture("old-client")
    live.write_text(json.dumps(current))
    pending.write_text(json.dumps(_direct_google_fixture("new-client")))
    monkeypatch.setattr("app.scripts.sync_xray_clients.XRAY_CONFIG_PATH", live)
    command = shlex.split(_replica_local_egress_command(str(pending)))
    command[0] = sys.executable
    completed = subprocess.run(command, capture_output=True, text=True)
    assert completed.returncode == 0
    result = json.loads(pending.read_text())
    assert result["outbounds"] == [
        current["outbounds"][0],
        {"tag": "gemini-direct-ipv6", "protocol": "freedom",
         "streamSettings": {"sockopt": {"domainStrategy": "UseIPv6"}}},
    ]
    assert result["inbounds"][0]["settings"]["clients"][0]["id"] == "new-client"


@pytest.mark.skipif(os.name != "posix", reason="POSIX ownership and permissions")
def test_write_text_atomically_preserves_env_owner_group_and_mode(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("before=true\n", encoding="utf-8")
    env_path.chmod(0o640)
    before = env_path.stat()

    write_text_atomically(env_path, "after=true\n")

    after = env_path.stat()
    assert env_path.read_text(encoding="utf-8") == "after=true\n"
    assert (after.st_uid, after.st_gid) == (before.st_uid, before.st_gid)
    assert after.st_mode & 0o777 == 0o640


def test_get_xray_replicas_supports_json_list(monkeypatch):
    replicas = [
        {"host": "de.example.com", "port": 22, "ssh_key": "/keys/de"},
        {"host": "fi.example.com", "user": "vpn", "port": 2200},
    ]
    monkeypatch.setattr(settings, "xray_replicas_json", json.dumps(replicas))

    assert get_xray_replicas() == [
        {
            "host": "de.example.com",
            "user": "root",
            "port": 22,
            "ssh_key": "/keys/de",
            "mode": "replace",
        },
        {
            "host": "fi.example.com",
            "user": "vpn",
            "port": 2200,
            "ssh_key": "",
            "mode": "replace",
        },
    ]


def test_get_xray_replicas_keeps_legacy_config(monkeypatch):
    monkeypatch.setattr(settings, "xray_replicas_json", "")
    monkeypatch.setattr(settings, "xray_replica_host", "de.example.com")
    monkeypatch.setattr(settings, "xray_replica_user", "root")
    monkeypatch.setattr(settings, "xray_replica_port", 2200)
    monkeypatch.setattr(settings, "xray_replica_ssh_key", "/keys/de")

    assert get_xray_replicas() == [
        {
            "host": "de.example.com",
            "user": "root",
            "port": 2200,
            "ssh_key": "/keys/de",
        }
    ]


def test_get_xray_replicas_falls_back_when_json_is_invalid(monkeypatch):
    monkeypatch.setattr(settings, "xray_replicas_json", "not-json")
    monkeypatch.setattr(settings, "xray_replica_host", "de.example.com")
    monkeypatch.setattr(settings, "xray_replica_user", "root")
    monkeypatch.setattr(settings, "xray_replica_port", 22)
    monkeypatch.setattr(settings, "xray_replica_ssh_key", "")

    assert get_xray_replicas()[0]["host"] == "de.example.com"


def test_ensure_reality_bridge_inbound_is_explicit_and_idempotent(monkeypatch):
    monkeypatch.setattr(settings, "vless_reality_port", 8443)
    monkeypatch.setattr(settings, "vless_reality_target", "ru.deytt.space:443")
    monkeypatch.setattr(settings, "vless_reality_server_name", "ru.deytt.space")
    monkeypatch.setattr(settings, "vless_reality_private_key", "private-key")
    monkeypatch.setattr(settings, "vless_reality_public_key", "public-key")
    monkeypatch.setattr(settings, "vless_reality_short_id", "0123456789abcdef")
    monkeypatch.setattr(settings, "vless_xhttp_path", "/api/v2/stream-events")

    service = {"id": "service-uuid", "email": "service-ru-de-egress@deytt.invalid", "level": 0}
    config = {"inbounds": []}

    assert ensure_reality_bridge_inbound(config, service) is True
    assert ensure_reality_bridge_inbound(config, service) is False
    inbound = config["inbounds"][0]
    # Слушаем 0.0.0.0: tcp/8443 закрыт файрволом, и nftables остаются единственной
    # точкой доступа — так бридж доступен репликам, но не зондирующим снаружи.
    assert inbound["listen"] == "0.0.0.0"
    assert inbound["port"] == 8443
    assert inbound["protocol"] == "vless"
    assert inbound["settings"]["clients"] == [service]
    assert inbound["streamSettings"]["security"] == "reality"
    assert inbound["streamSettings"]["xhttpSettings"] == {
        "path": "/api/v2/stream-events",
        "mode": "packet-up",
    }


def test_ensure_reality_bridge_rejects_partial_settings(monkeypatch):
    monkeypatch.setattr(settings, "vless_reality_target", "ru.deytt.space:443")
    monkeypatch.setattr(settings, "vless_reality_server_name", "")
    monkeypatch.setattr(settings, "vless_reality_private_key", "private-key")
    monkeypatch.setattr(settings, "vless_reality_public_key", "public-key")
    monkeypatch.setattr(settings, "vless_reality_short_id", "0123456789abcdef")

    import pytest

    with pytest.raises(ValueError, match="requires target"):
        ensure_reality_bridge_inbound({}, {"id": "service-uuid"})


def test_ensure_vless_tcp_tls_inbound_is_explicit_and_idempotent(monkeypatch):
    monkeypatch.setattr(settings, "vless_tcp_tls_port", 9443)
    monkeypatch.setattr(settings, "vless_tcp_tls_cert", "/etc/hysteria/auto-pick-fullchain.pem")
    monkeypatch.setattr(settings, "vless_tcp_tls_key", "/etc/hysteria/auto-pick-privkey.pem")
    clients = [{"id": "client-uuid"}]
    config = {"inbounds": []}

    assert ensure_vless_tcp_tls_inbound(config, clients) is True
    assert ensure_vless_tcp_tls_inbound(config, clients) is False
    inbound = config["inbounds"][0]
    assert inbound["listen"] == "127.0.0.1"
    assert inbound["port"] == 9443
    assert inbound["tag"] == "vless-tcp-tls"
    assert inbound["streamSettings"] == {
        "network": "tcp",
        "security": "tls",
        "tlsSettings": {
            "certificates": [{
                "certificateFile": "/etc/hysteria/auto-pick-fullchain.pem",
                "keyFile": "/etc/hysteria/auto-pick-privkey.pem",
            }]
        },
    }


def test_ensure_vless_tcp_tls_rejects_occupied_port(monkeypatch):
    monkeypatch.setattr(settings, "vless_tcp_tls_port", 9443)
    config = {"inbounds": [{"listen": "127.0.0.1", "port": 9443, "protocol": "socks"}]}

    import pytest

    with pytest.raises(ValueError, match="occupied by an incompatible inbound"):
        ensure_vless_tcp_tls_inbound(config, [])


def test_ensure_vless_ws_inbound_is_loopback_and_idempotent(monkeypatch):
    monkeypatch.setattr(settings, "vless_ws_internal_port", 20446)
    monkeypatch.setattr(settings, "vless_ws_path", "/api/v2/vless-events")
    clients = [{"id": "client-uuid"}]
    config = {"inbounds": []}

    assert ensure_vless_ws_inbound(config, clients) is True
    assert ensure_vless_ws_inbound(config, clients) is False
    assert config["inbounds"] == [{
        "listen": "127.0.0.1",
        "port": 20446,
        "tag": "vless-ws",
        "protocol": "vless",
        "settings": {"clients": clients, "decryption": "none"},
        "streamSettings": {
            "network": "ws",
            "security": "none",
            "wsSettings": {"path": "/api/v2/vless-events"},
        },
    }]


def test_sync_xray_replica_uses_unique_remote_temp_paths(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        # Реплика считает сертификат общего endpoint — inbound автоподбора
        # остаётся в передаваемом конфиге.
        return SimpleNamespace(returncode=0, stdout="cert=yes\n", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    replica = {"host": "edge.example.com", "user": "root", "mode": "replace"}

    assert sync_xray_replica(replica) is True
    assert sync_xray_replica(replica) is True

    destinations = [args[-1] for args in calls if args[0] == "scp"]
    assert len(destinations) == 2
    assert destinations[0] != destinations[1]
    assert all(
        destination.startswith("root@edge.example.com:/tmp/xray-config.")
        for destination in destinations
    )


def test_sync_xray_docker_replica_validates_and_restarts_container(monkeypatch, tmp_path):
    calls = []
    source_config = tmp_path / "central-config.json"
    source_config.write_text("{}", encoding="utf-8")

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    monkeypatch.setattr("app.scripts.sync_xray_clients._replica_supports_auto_pick", lambda _: False)
    monkeypatch.setattr("app.scripts.sync_xray_clients._replica_carries_auto_pick_reality", lambda _: False)
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients._config_guard_command",
        lambda path, mode: f"guard --candidate {path} --mode {mode}",
    )
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients._prepare_replica_config",
        lambda **kwargs: (source_config, None),
    )

    assert sync_xray_replica({
        "host": "edge.example.com", "user": "root", "mode": "docker",
    }) is True

    activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert "guard --candidate /tmp/xray-config." in activate
    assert "--mode docker" in activate
    assert "systemctl restart xray" not in activate
    assert "-g xray-config" not in activate
    assert "SupplementaryGroups" not in activate


def test_sync_xray_replica_rewrites_ru_de_bridge_to_validated_tls(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    monkeypatch.setattr(settings, "ru_de_bridge_transport", "xhttp_tls")
    monkeypatch.setattr(settings, "ru_de_bridge_host", "de.example.com")
    monkeypatch.setattr(settings, "ru_de_bridge_sni", "de.example.com")
    monkeypatch.setattr(settings, "ru_de_bridge_port", 443)

    assert sync_xray_replica({"host": "ru.example.com", "user": "root", "mode": "managed-users"}) is True

    activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert "de.example.com" in activate
    assert '"security":"tls"' in activate
    assert '"mode":"auto"' in activate


def test_managed_replica_merge_adds_and_updates_vless_ws_inbound(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    monkeypatch.setattr(settings, "vless_ws_internal_port", 20446)

    assert sync_xray_replica({
        "host": "managed.example.com", "user": "root", "mode": "managed-users",
    }) is True

    activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert 'port == 20446 and .tag == "vless-ws"' in activate
    assert '.inbounds += [([ $source[0].inbounds[]' in activate
    assert "VLESS WS port is occupied by an incompatible inbound" in activate


def test_managed_replica_merge_appends_reality_with_target_override(monkeypatch):
    """Managed-реплика получает Reality-inbound и пер-репличный target из merge.

    Центральный конфиг для managed-реплики — только источник клиентов, поэтому
    и доставка Reality-inbound, и переопределение target (владелец маски
    ru.deytt.space иначе зациклил бы Reality на собственный stream) обязаны
    быть частью jq-merge.
    """
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    monkeypatch.setattr(settings, "vless_ws_internal_port", 20446)
    monkeypatch.setattr(settings, "auto_pick_reality_backend_port", 9444)
    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    monkeypatch.setattr(settings, "auto_pick_replica_hosts", "ru.example.com")

    assert sync_xray_replica({
        "host": "ru.example.com", "user": "root", "mode": "managed-users",
        "reality_target": "127.0.0.1:10443",
    }) is True

    activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert "--argjson carry_reality true" in activate
    assert "--arg reality_target 127.0.0.1:10443" in activate
    assert "VLESS Reality port is occupied by an incompatible inbound" in activate
    assert 'and .tag == "vless-auto-pick-reality") ]' in activate
    assert "then .streamSettings = $reality_inbound.streamSettings else . end)" in activate
    assert "then .streamSettings.realitySettings.target = $reality_target" in activate


def test_managed_replica_merge_strips_reality_when_not_carrying(monkeypatch):
    """Без права на Reality managed-merge срезает inbound, а не оставляет мёртвым."""
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    monkeypatch.setattr(settings, "vless_ws_internal_port", 20446)
    monkeypatch.setattr(settings, "auto_pick_transport", "ws")

    assert sync_xray_replica({
        "host": "ru.example.com", "user": "root", "mode": "managed-users",
    }) is True

    activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert "--argjson carry_reality false" in activate
    assert '.inbounds |= map(select(.tag != "vless-auto-pick-reality"))' in activate


def test_get_xray_replicas_preserves_reality_target(monkeypatch):
    """Нормализация реплик не теряет пер-репличный reality_target."""
    from app.scripts.sync_xray_clients import get_xray_replicas

    monkeypatch.setattr(
        settings, "xray_replicas_json",
        '[{"host":"ru.example.com","user":"root","port":22,'
        '"ssh_key":"/keys/ru","mode":"managed-users","reality_target":"127.0.0.1:10443"}]',
    )
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients.registered_xray_replicas", lambda: [],
    )

    assert get_xray_replicas() == [{
        "host": "ru.example.com", "user": "root", "port": 22,
        "ssh_key": "/keys/ru", "mode": "managed-users",
        "reality_target": "127.0.0.1:10443",
    }]


def test_apply_reality_target_override_touched_only_reality_inbound():
    config = {
        "inbounds": [
            {
                "listen": "127.0.0.1", "port": 9444, "protocol": "vless",
                "tag": "vless-auto-pick-reality",
                "settings": {"clients": []},
                "streamSettings": {
                    "network": "tcp", "security": "reality",
                    "realitySettings": {"target": "ru.deytt.space:443"},
                },
            },
            {
                "listen": "0.0.0.0", "port": 8443, "protocol": "vless",
                "tag": "vless-reality-bridge",
                "settings": {"clients": []},
                "streamSettings": {
                    "network": "xhttp", "security": "reality",
                    "realitySettings": {"target": "ru.deytt.space:443"},
                },
            },
        ],
    }

    assert apply_reality_target_override(config, " 127.0.0.1:10443 ") is True
    assert config["inbounds"][0]["streamSettings"]["realitySettings"]["target"] \
        == "127.0.0.1:10443"
    assert config["inbounds"][1]["streamSettings"]["realitySettings"]["target"] \
        == "ru.deytt.space:443"
    assert apply_reality_target_override(config, "") is False
    assert apply_reality_target_override(config, None) is False


def _disable_reality_bridge(monkeypatch):
    for field in (
        "vless_reality_target", "vless_reality_server_name",
        "vless_reality_private_key", "vless_reality_public_key",
        "vless_reality_short_id",
    ):
        monkeypatch.setattr(settings, field, "")


def _fixture_central_config(monkeypatch, tmp_path):
    """Центральный конфиг с loopback-XHTTP и публичным TCP+TLS inbound."""
    config = {
        "inbounds": [
            {
                "listen": "127.0.0.1", "port": 20443, "protocol": "vless",
                "settings": {"clients": [{"id": "uuid-1"}]},
            },
            {
                "listen": "0.0.0.0", "port": 9443, "protocol": "vless",
                "tag": "vless-tcp-tls",
                "settings": {"clients": [{"id": "uuid-1"}]},
            },
        ],
        "outbounds": [],
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr("app.scripts.sync_xray_clients.XRAY_CONFIG_PATH", path)
    monkeypatch.setattr(settings, "vless_tcp_tls_backend_port", 9443)
    return path


def test_prepare_replica_config_drops_tcp_tls_for_unprovisioned_replica(monkeypatch, tmp_path):
    _disable_reality_bridge(monkeypatch)
    _fixture_central_config(monkeypatch, tmp_path)

    def ports_of(include_tcp_tls):
        path, temp = _prepare_replica_config(include_tcp_tls=include_tcp_tls)
        try:
            return [inbound["port"] for inbound in json.loads(path.read_text())["inbounds"]]
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    assert ports_of(False) == [20443]
    assert ports_of(True) == [20443, 9443]


def test_prepare_replica_config_without_central_file_returns_it_untouched(monkeypatch, tmp_path):
    from app.scripts import sync_xray_clients

    _disable_reality_bridge(monkeypatch)
    missing = tmp_path / "absent" / "config.json"
    monkeypatch.setattr(sync_xray_clients, "XRAY_CONFIG_PATH", missing)

    assert _prepare_replica_config(include_tcp_tls=False) == (missing, None)


def test_prepare_replica_config_applies_reality_target_override(monkeypatch, tmp_path):
    """Override target в Python-подготовке: docker/host-реплика — владелец маски."""
    _disable_reality_bridge(monkeypatch)
    config = {
        "inbounds": [
            {
                "listen": "127.0.0.1", "port": 9444, "protocol": "vless",
                "tag": "vless-auto-pick-reality",
                "settings": {"clients": [{"id": "uuid-1"}]},
                "streamSettings": {
                    "network": "tcp", "security": "reality",
                    "realitySettings": {"target": "ru.deytt.space:443"},
                },
            },
        ],
        "outbounds": [],
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr("app.scripts.sync_xray_clients.XRAY_CONFIG_PATH", path)
    monkeypatch.setattr(settings, "auto_pick_reality_backend_port", 9444)

    path, temp = _prepare_replica_config(reality_target="127.0.0.1:10443")
    try:
        reality = json.loads(path.read_text())["inbounds"][0]
        assert reality["streamSettings"]["realitySettings"]["target"] == "127.0.0.1:10443"
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

    path, temp = _prepare_replica_config()
    try:
        reality = json.loads(path.read_text())["inbounds"][0]
        assert reality["streamSettings"]["realitySettings"]["target"] == "ru.deytt.space:443"
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def test_local_reality_target_stays_central_only_and_replicas_keep_fleet_target(monkeypatch, tmp_path):
    """AUTO_PICK_REALITY_LOCAL_TARGET overrides central target without leaking to replicas."""
    _disable_reality_bridge(monkeypatch)
    monkeypatch.setenv("AUTO_PICK_REALITY_LOCAL_TARGET", "127.0.0.1:10443")
    monkeypatch.setattr(settings, "auto_pick_reality_target", "front.deytt.space:443")
    monkeypatch.setattr(settings, "auto_pick_reality_sni", "front.deytt.space")
    monkeypatch.setattr(settings, "auto_pick_reality_private_key", "priv-key")
    monkeypatch.setattr(settings, "auto_pick_reality_short_id", "abcd1234")
    monkeypatch.setattr(settings, "auto_pick_reality_backend_port", 9444)

    from app.scripts.sync_xray_clients import ensure_auto_pick_reality_inbound

    central = {"inbounds": [], "outbounds": []}
    assert ensure_auto_pick_reality_inbound(
        central, [{"id": "uuid-1", "email": "u@deytt.invalid"}]
    ) is True
    assert central["inbounds"][0]["streamSettings"]["realitySettings"]["target"] == "127.0.0.1:10443"

    path = tmp_path / "config.json"
    path.write_text(json.dumps(central), encoding="utf-8")
    monkeypatch.setattr("app.scripts.sync_xray_clients.XRAY_CONFIG_PATH", path)

    replica_path, temp = _prepare_replica_config()
    try:
        reality = json.loads(replica_path.read_text())["inbounds"][0]
        assert reality["streamSettings"]["realitySettings"]["target"] == "front.deytt.space:443"
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def test_replica_supports_auto_pick_requires_certificate_or_existing_listener(monkeypatch):
    cases = [
        ("cert=yes\n", 0, True),
        ("inbound=yes\n", 0, True),
        ("", 0, False),
        ("", 255, True),      # SSH недоступен: listener нельзя молча срезать
    ]
    for index, (stdout, returncode, expected) in enumerate(cases):
        monkeypatch.setattr("app.scripts.sync_xray_clients._AUTO_PICK_SUPPORT_CACHE", {})
        monkeypatch.setattr(
            "app.scripts.sync_xray_clients.subprocess.run",
            lambda args, **kwargs: SimpleNamespace(returncode=returncode, stdout=stdout, stderr=""),
        )
        replica = {"host": f"edge{index}.example.com", "user": "root", "port": 22}
        assert _replica_supports_auto_pick(replica) is expected


def test_replica_supports_auto_pick_caches_probe_per_host(monkeypatch):
    calls = []
    monkeypatch.setattr("app.scripts.sync_xray_clients._AUTO_PICK_SUPPORT_CACHE", {})
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients.subprocess.run",
        lambda args, **kwargs: calls.append(args)
        or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    replica = {"host": "cached.example.com", "user": "root", "port": 22}

    assert _replica_supports_auto_pick(replica) is False
    assert _replica_supports_auto_pick(replica) is False
    assert len(calls) == 1


def test_register_edge_migrates_legacy_xray_replica_and_appends_region():
    nodes, replicas = update_edge_lists(
        {
            "XRAY_REPLICA_HOST": "de.example.com",
            "XRAY_REPLICA_SSH_KEY": "/keys/de",
        },
        label="🇫🇮",
        domain="fi.example.com",
        ssh_host="fi.example.com",
        ssh_user="root",
        ssh_port=22,
        ssh_key="/keys/fi",
        trojan_host="tr-fi.example.com",
    )

    assert [node["label"] for node in nodes] == ["🇫🇮"]
    assert nodes[0]["trojan_host"] == "tr-fi.example.com"
    assert [replica["host"] for replica in replicas] == [
        "de.example.com",
        "fi.example.com",
    ]


def test_register_edge_is_idempotent_for_the_same_domain():
    env_values = {
        "EDGE_NODES_JSON": json.dumps(
            [
                {
                    "label": "🇩🇪",
                    "hysteria_host": "de.example.com",
                    "vless_host": "de.example.com",
                }
            ]
        ),
        "XRAY_REPLICAS_JSON": json.dumps(
            [
                {
                    "host": "de.example.com",
                    "user": "root",
                    "port": 22,
                    "ssh_key": "/keys/old",
                }
            ]
        ),
    }

    nodes, replicas = update_edge_lists(
        env_values,
        label="🇩🇪",
        domain="de.example.com",
        ssh_host="de.example.com",
        ssh_user="root",
        ssh_port=2200,
        ssh_key="/keys/new",
        trojan_host="tr-de.example.com",
    )

    assert len(nodes) == 1
    assert nodes[0]["trojan_host"] == "tr-de.example.com"
    assert replicas == [
        {"host": "de.example.com", "user": "root", "port": 2200, "ssh_key": "/keys/new"}
    ]


def test_register_edge_records_docker_xray_mode():
    _, replicas = update_edge_lists(
        {}, label="🇫🇮", domain="fi.example.com", ssh_host="fi.example.com",
        ssh_user="root", ssh_port=22, ssh_key="/keys/fi",
        trojan_host="fi.example.com", xray_mode="docker",
    )

    assert replicas == [{
        "host": "fi.example.com", "user": "root", "port": 22,
        "ssh_key": "/keys/fi", "mode": "docker",
    }]


def test_happ_edge_obfs_is_disabled_for_legacy_nodes(monkeypatch, tmp_path):
    registry = tmp_path / "edge-nodes.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "label": "🇩🇪",
                    "domain": "de.example.com",
                    "include_obfs": True,
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "edge_registry_path", registry)
    monkeypatch.setattr(settings, "hysteria_edge_obfs_enabled", False)

    assert happ_nodes()[0]["include_obfs"] is False


def test_happ_edge_obfs_can_be_enabled_after_edge_reprovision(monkeypatch, tmp_path):
    registry = tmp_path / "edge-nodes.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "label": "🇩🇪",
                    "domain": "de.example.com",
                    "include_obfs": True,
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "edge_registry_path", registry)
    monkeypatch.setattr(settings, "hysteria_edge_obfs_enabled", True)

    assert happ_nodes()[0]["include_obfs"] is True


def test_happ_edge_keeps_per_node_vless_transport(monkeypatch, tmp_path):
    registry = tmp_path / "edge-nodes.json"
    registry.write_text(
        json.dumps([
            {
                "label": "🇷🇺",
                "domain": "ru.example.com",
                "vless_front_host": "tr-ru.example.com",
                "vless_transport": "ws",
            }
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "edge_registry_path", registry)

    assert happ_nodes()[0]["vless_transport"] == "ws"


def test_happ_edge_keeps_hysteria_relay_settings(monkeypatch, tmp_path):
    registry = tmp_path / "edge-nodes.json"
    registry.write_text(
        json.dumps([
            {
                "label": "🇷🇺",
                "domain": "ru.example.com",
                "hysteria_front_host": "nl.example.com",
                "hysteria_sni_host": "ru.example.com",
                "hysteria_port_overrides": {"apple_proxy": "9443"},
            }
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "edge_registry_path", registry)

    node = happ_nodes()[0]
    assert node["hysteria_front_host"] == "nl.example.com"
    assert node["hysteria_sni_host"] == "ru.example.com"
    assert node["hysteria_port_overrides"] == {"apple_proxy": "9443"}


def _configure_auto_pick_reality(monkeypatch, **overrides):
    """Полный набор настроек Reality для строки автоподбора."""
    values = {
        "auto_pick_transport": "reality",
        "auto_pick_public_port": 443,
        "auto_pick_reality_backend_port": 9444,
        "auto_pick_reality_target": "mask.example.com:443",
        "auto_pick_reality_sni": "mask.example.com",
        "auto_pick_reality_private_key": "p" * 43,
        "auto_pick_reality_public_key": "u" * 43,
        "auto_pick_reality_short_id": "0a1b2c3d",
        "auto_pick_replica_hosts": "de.example.com",
    }
    values.update(overrides)
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


def test_ensure_auto_pick_reality_inbound_is_loopback_and_idempotent(monkeypatch):
    _configure_auto_pick_reality(monkeypatch)
    clients = [{"id": "uuid-1", "email": "u@deytt.invalid"}]
    config = {"inbounds": []}

    assert ensure_auto_pick_reality_inbound(config, clients) is True
    inbound = config["inbounds"][0]
    # Публичным остаётся только 443 с маршрутизацией по SNI, поэтому listener loopback.
    assert inbound["listen"] == "127.0.0.1"
    assert inbound["port"] == 9444
    reality = inbound["streamSettings"]["realitySettings"]
    assert reality["serverNames"] == ["mask.example.com"]
    assert reality["target"] == "mask.example.com:443"
    assert reality["shortIds"] == ["0a1b2c3d"]
    assert inbound["settings"]["clients"][0]["flow"] == "xtls-rprx-vision"
    assert "flow" not in clients[0], "общий список клиентов нельзя мутировать"
    assert ensure_auto_pick_reality_inbound(config, clients) is False


def test_ensure_auto_pick_reality_inbound_requires_keys_and_free_port(monkeypatch):
    _configure_auto_pick_reality(monkeypatch, auto_pick_reality_private_key="")
    with pytest.raises(ValueError, match="REALITY auto-pick needs"):
        ensure_auto_pick_reality_inbound({"inbounds": []}, [])

    _configure_auto_pick_reality(monkeypatch)
    occupied = {"inbounds": [{"port": 9444, "protocol": "vless", "tag": "other"}]}
    with pytest.raises(ValueError, match="occupied"):
        ensure_auto_pick_reality_inbound(occupied, [])


def test_reality_inbound_follows_configured_flow(monkeypatch):
    """URI и inbound берут flow из одного места — расхождение вешает TCP-поток."""
    _configure_auto_pick_reality(monkeypatch, auto_pick_reality_flow="")
    config = {"inbounds": []}
    ensure_auto_pick_reality_inbound(config, [{"id": "uuid-1"}])
    assert "flow" not in config["inbounds"][0]["settings"]["clients"][0]

    _configure_auto_pick_reality(monkeypatch, auto_pick_reality_flow="xtls-rprx-direct")
    assert ensure_auto_pick_reality_inbound(config, [{"id": "uuid-1"}]) is True
    assert config["inbounds"][0]["settings"]["clients"][0]["flow"] == "xtls-rprx-direct"


def test_strip_auto_pick_reality_inbound_keeps_other_listeners(monkeypatch):
    _configure_auto_pick_reality(monkeypatch)
    config = {"inbounds": [
        {"listen": "127.0.0.1", "port": 20443, "protocol": "vless"},
        {"listen": "127.0.0.1", "port": 9444, "protocol": "vless",
         "tag": "vless-auto-pick-reality",
         "streamSettings": {"security": "reality"}},
    ]}

    assert strip_auto_pick_reality_inbound(config) is True
    assert [inbound["port"] for inbound in config["inbounds"]] == [20443]
    assert strip_auto_pick_reality_inbound(config) is False


def test_replica_carries_auto_pick_reality_only_for_endpoint_hosts(monkeypatch):
    _configure_auto_pick_reality(monkeypatch)
    assert _replica_carries_auto_pick_reality({"host": "de.example.com"}) is True
    assert _replica_carries_auto_pick_reality({"host": "fl.example.com"}) is False

    monkeypatch.setattr(settings, "auto_pick_transport", "tcp_tls")
    assert _replica_carries_auto_pick_reality({"host": "de.example.com"}) is False


def test_prepare_replica_config_drops_reality_outside_endpoint(monkeypatch, tmp_path):
    _disable_reality_bridge(monkeypatch)
    _configure_auto_pick_reality(monkeypatch)
    path = _fixture_central_config(monkeypatch, tmp_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    ensure_auto_pick_reality_inbound(config, [{"id": "uuid-1"}])
    path.write_text(json.dumps(config), encoding="utf-8")

    source, temp = _prepare_replica_config(include_tcp_tls=True, include_reality=False)
    try:
        ports = [inbound.get("port") for inbound in json.loads(source.read_text())["inbounds"]]
        assert 9443 in ports
        assert 9444 not in ports, "приватный ключ уезжает только на край endpoint'а"
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def test_prepare_replica_config_keeps_reality_for_endpoint_replica(monkeypatch, tmp_path):
    _disable_reality_bridge(monkeypatch)
    _configure_auto_pick_reality(monkeypatch)
    path = _fixture_central_config(monkeypatch, tmp_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    ensure_auto_pick_reality_inbound(config, [{"id": "uuid-1"}])
    path.write_text(json.dumps(config), encoding="utf-8")

    source, temp = _prepare_replica_config(include_tcp_tls=True, include_reality=True)
    try:
        ports = [inbound.get("port") for inbound in json.loads(source.read_text())["inbounds"]]
        assert 9443 in ports and 9444 in ports
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def test_xray_config_error_surfaces_the_real_reason(monkeypatch):
    """Без stderr отказ выглядит как «конфиг плохой» без единой зацепки."""
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(
            returncode=1, stdout="",
            stderr=(
                "Xray 26.3.27 (OpenSource)\n"
                "Failed to start: infra/conf: Failed to build TLS config. > "
                "open /etc/hysteria/auto-pick-fullchain.pem: permission denied\n"
            ),
        )

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    error = xray_config_error(Path("/tmp/probe.json"))

    assert "permission denied" in error
    assert calls[-1][-2:] == ["-config", str(Path("/tmp/probe.json"))]

    monkeypatch.setattr(
        "app.scripts.sync_xray_clients.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert xray_config_error(Path("/tmp/probe.json")) == ""

    def explode(*args, **kwargs):
        raise OSError("binary not found")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", explode)
    assert "не выполнился" in xray_config_error(Path("/tmp/probe.json"))


def _active_stream_routes(conf: str) -> dict[str, str]:
    """Заменить SNI → backend из map'а маршрутизации, игнорируя комментарии."""
    routes: dict[str, str] = {}
    inside = False
    for line in conf.splitlines():
        stripped = line.strip()
        if stripped.startswith("map $ssl_preread_server_name $deytt_stream_backend"):
            inside = True
            continue
        if not inside:
            continue
        if stripped.startswith("}"):
            break
        if not stripped or stripped.startswith("#") or stripped.startswith("default"):
            continue
        stripped = stripped.split("#", 1)[0].strip()
        sni, _, backend = stripped.partition(" ")
        routes[sni.strip()] = backend.rstrip(";").strip()
    return routes


def test_stream_conf_routes_match_selected_auto_pick_transport():
    """Сырой SNI уходит к Xray только когда он реально опубликован.

    Для ws/xhttp SNI endpoint'а обязан доставаться nginx: маршрут к сырому
    listener'у отрезает HTTP-обёртку, и клиент получает соединение без трафика.
    Тестовые настройки держат дефолтный ws, поэтому raw TLS обязан оставаться
    закомментированным; опубликованный Reality проверяет
    test_stream_conf_reality_route_active_matches_reality_transport.
    """
    conf = STREAM_CONF.read_text(encoding="utf-8")
    routes = _active_stream_routes(conf)

    assert settings.auto_pick_transport == "ws"
    assert settings.vless_tcp_tls_sni not in routes
    # Отключение — комментарий, а не удаление: возврат к сырому транспорту обязан
    # быть возможен одной строкой, без восстановления портов по памяти.
    disabled = re.compile(
        rf"^\s*#\s*{re.escape(settings.vless_tcp_tls_sni)}\s+"
        rf"127\.0\.0\.1:{settings.vless_tcp_tls_backend_port};",
        re.MULTILINE,
    )
    assert disabled.search(conf), (
        f"нет закомментированного маршрута {settings.vless_tcp_tls_sni} → "
        f"{settings.vless_tcp_tls_backend_port}"
    )
    for sni in (settings.vless_tcp_tls_sni, settings.auto_pick_reality_sni):
        assert re.search(rf"^\s*{re.escape(sni)}\s+1;\s*$", conf, re.MULTILINE), (
            f"{sni} пропал из stream-лога: при возврате к сырому транспорту "
            "сессии снова станут неотличимы от мёртвых"
        )


def test_stream_conf_reality_route_active_matches_reality_transport(monkeypatch):
    """Опубликованный REALITY маршрут соответствует AUTO_PICK_TRANSPORT=reality.

    Продакшен публикует автоподбор поверх REALITY: SNI vkvideo.ru ведёт на
    loopback :9444, raw TLS при этом остаётся отрезан, а комментарий-маршрут
    для возврата к TCP+TLS обязан сохраняться.
    """
    conf = STREAM_CONF.read_text(encoding="utf-8")
    routes = _active_stream_routes(conf)

    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    assert settings.auto_pick_reality_sni in routes, (
        "AUTO_PICK_TRANSPORT=reality публикуется, но маршрута "
        f"{settings.auto_pick_reality_sni} → :{settings.auto_pick_reality_backend_port} "
        "в stream-конфе нет"
    )
    assert routes[settings.auto_pick_reality_sni] == (
        f"127.0.0.1:{settings.auto_pick_reality_backend_port}"
    )
    assert settings.vless_tcp_tls_sni not in routes
    disabled_tls = re.compile(
        rf"^\s*#\s*{re.escape(settings.vless_tcp_tls_sni)}\s+"
        rf"127\.0\.0\.1:{settings.vless_tcp_tls_backend_port};",
        re.MULTILINE,
    )
    assert disabled_tls.search(conf), "маршрут возврата к raw TLS должен остаться"


def test_sync_xray_replica_installs_config_with_0640_mode(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.scripts.sync_xray_clients.subprocess.run", fake_run)
    monkeypatch.setattr(settings, "ru_de_bridge_transport", "xhttp_tls")
    monkeypatch.setattr(settings, "ru_de_bridge_host", "de.example.com")
    monkeypatch.setattr(settings, "ru_de_bridge_sni", "de.example.com")
    monkeypatch.setattr(
        "app.scripts.sync_xray_clients._config_guard_command",
        lambda path, mode: f"guard --candidate {path} --mode {mode}",
    )

    assert sync_xray_replica({"host": "edge.example.com", "user": "root", "mode": "replace"}) is True
    replace_activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert "--mode host" in replace_activate
    assert "groupadd --system xray-config" in replace_activate
    assert "SupplementaryGroups=xray-config" in replace_activate
    assert replace_activate.index("chown root:xray-config") < replace_activate.index("guard --candidate")
    assert "0644" not in replace_activate

    calls.clear()
    assert sync_xray_replica({"host": "ru.example.com", "user": "root", "mode": "managed-users"}) is True
    managed_activate = [args[-1] for args in calls if args[0] == "ssh"][-1]
    assert "--mode host" in managed_activate
    assert ".merged.json --mode host" in managed_activate
    assert managed_activate.index("chown root:xray-config") < managed_activate.index("guard --candidate")
    assert "0644" not in managed_activate


@pytest.mark.parametrize("root,password", [(False, ""), (False, "test-password"), (True, "")])
def test_local_guard_runs_one_transaction_before_cleaning_candidate(monkeypatch, tmp_path, root, password):
    from app.scripts import sync_xray_clients as sync
    pending = tmp_path / "pending.json"
    pending.write_text('{"new":true}')
    live = tmp_path / "config.json"
    live.write_text('{"old":true}')
    calls = []
    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(sync, "XRAY_CONFIG_PATH", live)
    monkeypatch.setattr(sync.os, "geteuid", lambda: 0 if root else 1000, raising=False)
    monkeypatch.setattr(sync.subprocess, "run", fake_run)
    _install_local_xray_config(str(pending), password)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert "xray_config_guard.py" in args[args.index("--candidate") - 1]
    assert args[-6:] == ["--candidate", str(pending), "--live", str(live), "--mode", "host"]
    if not root:
        assert args[:2] == ["sudo", "-S" if password else "-n"]
    assert password == "" or password not in args
    assert kwargs.get("input") == (password + "\n" if password and not root else None)
    assert kwargs["timeout"] == sync.XRAY_GUARD_TIMEOUT_SECONDS
    # Only the privileged guard may replace the live file, never its caller.
    assert live.read_text() == '{"old":true}'
    assert not pending.exists()


def test_local_guard_rejection_retains_live_bytes_and_candidate(monkeypatch, tmp_path):
    from app.scripts import sync_xray_clients as sync
    pending = tmp_path / "pending.json"
    pending.write_text('{"new":true}')
    live = tmp_path / "config.json"
    live.write_text('{"old":true}')
    monkeypatch.setattr(sync, "XRAY_CONFIG_PATH", live)
    monkeypatch.setattr(sync.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1, stderr="secret-example"))
    with pytest.raises(RuntimeError, match="guarded activation") as error:
        _install_local_xray_config(str(pending), "")
    assert "secret-example" not in str(error.value)
    assert live.read_text() == '{"old":true}'
    assert pending.exists()


@pytest.mark.parametrize("activation_failure", [False, True])
def test_rollout_skips_unreachable_copy_but_stops_after_failed_activation(monkeypatch, tmp_path, activation_failure):
    from app.scripts import sync_xray_clients as sync
    pending = tmp_path / "candidate.json"
    pending.write_text("{}")
    copied = []
    monkeypatch.setattr(sync, "get_xray_replicas", lambda: [
        {"host": "first.example", "mode": "docker"},
        {"host": "second.example", "mode": "docker"},
    ])
    monkeypatch.setattr(sync, "_replica_supports_auto_pick", lambda _: False)
    monkeypatch.setattr(sync, "_replica_carries_auto_pick_reality", lambda _: False)
    monkeypatch.setattr(sync, "_prepare_replica_config", lambda **kwargs: (pending, None))
    monkeypatch.setattr(sync, "_config_guard_command", lambda path, mode: "guard --mode " + mode)
    def fake_run(args, **kwargs):
        if args[0] == "scp":
            copied.append(args[-1].split(":")[0])
            return SimpleNamespace(
                returncode=255 if len(copied) == 1 and not activation_failure else 0,
                stdout="", stderr="",
            )
        return SimpleNamespace(
            returncode=1 if activation_failure and len(copied) == 1 else 0,
            stdout="", stderr="",
        )
    monkeypatch.setattr(sync.subprocess, "run", fake_run)
    assert sync.sync_xray_replicas() is (not activation_failure)
    assert copied == (["root@first.example"] if activation_failure else ["root@first.example", "root@second.example"])


@pytest.mark.asyncio
async def test_main_does_not_restart_again_after_guarded_activation(monkeypatch, tmp_path):
    from app.scripts import sync_xray_clients as sync
    live = tmp_path / "config.json"
    live.write_text("{}")
    async def subscriptions():
        return [(1, "test-token")]
    monkeypatch.setattr(settings, "pg_host", "127.0.0.1")
    monkeypatch.setattr(settings, "pg_db", "guard_test")
    monkeypatch.setattr(sync, "XRAY_CONFIG_PATH", live)
    monkeypatch.setattr(sync, "get_all_active_tokens_pg", subscriptions)
    monkeypatch.setattr(sync, "build_clients_section", lambda _: [])
    monkeypatch.setattr(sync, "build_trojan_users_section", lambda _: [])
    monkeypatch.setattr(sync, "update_xray_config", lambda *args: True)
    monkeypatch.setattr(sync, "sync_xray_replicas", lambda: True)
    def unexpected_reload():
        raise AssertionError("unguarded second restart")
    monkeypatch.setattr(sync, "reload_xray", unexpected_reload)
    assert await sync.main() is True


@pytest.mark.skipif(sys.platform == "win32", reason="Host bootstrap runs under POSIX shell")
def test_host_access_bootstrap_is_idempotent_and_checks_failures(monkeypatch, tmp_path):
    from app.scripts import sync_xray_clients as sync

    live = tmp_path / "config.json"
    live.write_text("{}")
    monkeypatch.setattr(sync, "XRAY_CONFIG_PATH", live)
    dropin = tmp_path / "xray.service.d"
    command = _host_xray_config_access_command().replace(
        "/etc/systemd/system/xray.service.d", str(dropin)
    )
    harness = tmp_path / "commands"
    harness.mkdir()
    log = tmp_path / "commands.log"
    group = tmp_path / "group-ready"
    grant = tmp_path / "grant-ready"
    fake_command = f"""#!{sys.executable}
import os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
with open({str(log)!r}, 'a') as handle:
    handle.write(name + ' ' + ' '.join(sys.argv[1:]) + '\\n')
group = pathlib.Path({str(group)!r})
grant = pathlib.Path({str(grant)!r})
if name == 'getent':
    sys.exit(0 if group.exists() else 2)
if name == 'groupadd':
    if os.environ.get('FAIL_GROUPADD'):
        sys.exit(1)
    group.touch()
if name == 'install':
    pathlib.Path(sys.argv[-1]).mkdir(exist_ok=True)
if name == 'systemctl':
    if sys.argv[1] == 'show':
        print('hysteria' + (' xray-config' if grant.exists() else '') + ' cert-extra')
    if sys.argv[1] == 'daemon-reload':
        grant.touch()
"""
    for name in ("getent", "groupadd", "systemctl", "install", "chown", "chmod"):
        executable = harness / name
        executable.write_text(fake_command)
        executable.chmod(0o755)
    env = dict(os.environ, PATH=str(harness) + os.pathsep + os.environ["PATH"])

    first = subprocess.run(["sh", "-c", command], env=env, capture_output=True)
    assert first.returncode == 0, first.stderr
    dropin_text = (dropin / "20-config-access.conf").read_text()
    assert dropin_text == "[Service]\nSupplementaryGroups=xray-config\n"
    assert dropin_text.count("\n") == 2
    assert "\\n" not in dropin_text
    entries = log.read_text().splitlines()
    assert entries.index(f"chown root:xray-config {live}") < entries.index("systemctl restart xray")
    assert "systemctl is-active --quiet xray" in entries

    log.write_text("")
    second = subprocess.run(["sh", "-c", command], env=env, capture_output=True)
    assert second.returncode == 0, second.stderr
    assert "groupadd" not in log.read_text()
    assert "daemon-reload" not in log.read_text()
    assert "restart" not in log.read_text()
    assert f"chmod 0640 {live}" in log.read_text()
    assert (dropin / "20-config-access.conf").read_text() == dropin_text

    group.unlink()
    log.write_text("")
    failed = subprocess.run(["sh", "-c", command], env=dict(env, FAIL_GROUPADD="1"), capture_output=True)
    assert failed.returncode != 0
    assert "chown" not in log.read_text()


@pytest.mark.asyncio
async def test_get_xray_stats_pins_user_known_hosts_file(monkeypatch):
    from app._protocols.stats import StatsMixin

    recorded_commands: list[tuple[str, ...]] = []

    class _Svc(StatsMixin):
        async def _run_cmd(self, *args):
            recorded_commands.append(args)
            return '{"stat": []}'

    monkeypatch.setattr(
        "app.scripts.sync_xray_clients.get_xray_replicas",
        lambda: [{"host": "de.example.com", "user": "root", "port": 2200, "ssh_key": "/keys/de"}],
    )

    service = _Svc()
    stats = await service.get_xray_stats()
    ssh_cmds = [cmd for cmd in recorded_commands if cmd and cmd[0] == "ssh"]
    assert len(ssh_cmds) == 1
    assert "UserKnownHostsFile=/home/deploy/.ssh/known_hosts" in ssh_cmds[0]
    assert stats.source_available is True


def test_get_all_active_tokens_filters_proxy_only_and_custom_0(tmp_path):
    import sqlite3
    from app.scripts.sync_xray_clients import get_all_active_tokens

    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE tg_users ("
        "tg_id INTEGER, sub_token TEXT, blocked_at TEXT, "
        "access_type TEXT, subscription_expires_at TEXT, subscription_tariff_code TEXT)"
    )
    cur.execute("INSERT INTO tg_users VALUES (1, 'valid1', NULL, 'premium', '2099-01-01 00:00:00', 'standard')")
    cur.execute("INSERT INTO tg_users VALUES (2, 'proxy1', NULL, 'premium', '2099-01-01 00:00:00', 'proxy_only_month')")
    cur.execute("INSERT INTO tg_users VALUES (3, 'custom0', NULL, 'premium', '2099-01-01 00:00:00', 'custom_0_dev')")
    cur.execute("INSERT INTO tg_users VALUES (4, 'custom1', NULL, 'premium', '2099-01-01 00:00:00', 'custom_1_dev')")
    conn.commit()
    conn.close()

    tokens = get_all_active_tokens(db_path)
    assert tokens == [(1, "valid1"), (4, "custom1")]


def test_update_xray_config_empty_clients_clears_inbounds_without_error(monkeypatch, tmp_path):
    import shutil
    from app.scripts.sync_xray_clients import update_xray_config, settings
    import app.scripts.sync_xray_clients as sync_mod

    config_path = tmp_path / "xray.json"
    initial_config = {
        "inbounds": [
            {
                "tag": "vless-reality-bridge",
                "protocol": "vless",
                "port": 443,
                "settings": {"clients": [{"id": "some-uuid"}]},
            },
            {
                "tag": "vless-ws",
                "protocol": "vless",
                "listen": "127.0.0.1",
                "port": settings.vless_ws_internal_port,
                "settings": {"clients": [{"id": "some-uuid"}]},
            },
        ],
        "outbounds": [],
    }
    config_path.write_text(json.dumps(initial_config))
    monkeypatch.setattr(sync_mod, "XRAY_CONFIG_PATH", config_path)
    monkeypatch.setattr(settings, "vless_reality_enable_central_listener", True)
    monkeypatch.setattr(sync_mod, "xray_config_error", lambda path: "")
    monkeypatch.setattr(sync_mod, "_install_local_xray_config", lambda temp_path, sudo_pass: shutil.copy(temp_path, config_path))

    changed = update_xray_config([], [])
    assert changed is True
    saved = json.loads(config_path.read_text())
    tags = [inb.get("tag") for inb in saved.get("inbounds", [])]
    assert "vless-reality-bridge" not in tags
    ws_inbound = next(inb for inb in saved.get("inbounds", []) if inb.get("tag") == "vless-ws")
    assert ws_inbound["settings"]["clients"] == []


