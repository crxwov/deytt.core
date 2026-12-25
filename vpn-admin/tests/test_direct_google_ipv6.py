"""Same-node Google IPv6 changes preserve other traffic and private state."""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

MODULE_PATH = Path(__file__).parents[2] / "tools" / "direct_google_ipv6.py"
SPEC = importlib.util.spec_from_file_location("direct_google_ipv6", MODULE_PATH)
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)


def xray():
    return {"inbounds": [{"tag": "users", "protocol": "trojan", "port": 8443,
        "settings": {"clients": [{"password": "private-test-secret"}]},
        "sniffing": {"routeOnly": True, "destOverride": ["fakedns"]}},
        {"tag": "control", "protocol": "dokodemo-door", "port": 8080}],
        "outbounds": [{"tag": "direct", "protocol": "freedom"}, {"tag": "block", "protocol": "blackhole"}],
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "ip": ["geoip:private"], "outboundTag": "block"}]}}


def test_xray_same_node_precedence_preservation_and_idempotence():
    original = xray()
    before = deepcopy(original)
    result = helper.transform_xray(original)
    assert original == before
    assert result["outbounds"][:-1] == original["outbounds"]
    assert result["outbounds"][-1] == {
        "tag": helper.TAG,
        "protocol": "freedom",
        "streamSettings": {"sockopt": {"domainStrategy": "UseIPv6"}},
    }
    assert result["routing"]["rules"][1:] == original["routing"]["rules"]
    assert result["routing"]["rules"][0]["domain"] == ["domain:" + x for x in helper.DOMAINS]
    assert len(result["inbounds"]) == len(original["inbounds"])
    assert result["inbounds"][0]["settings"] == original["inbounds"][0]["settings"]
    assert result["inbounds"][0]["sniffing"] == {"enabled": True, "routeOnly": True, "destOverride": ["fakedns", "http", "tls", "quic"]}
    assert result["inbounds"][1] == original["inbounds"][1]
    assert helper.transform_xray(result) == result


@pytest.mark.parametrize("strategy", ["UseIPv6", "UseIP", "ForceIPv4"])
def test_xray_migrates_existing_bundle_and_expands_google_domains(strategy):
    config = xray()
    config["outbounds"].append({"tag": helper.TAG, "protocol": "freedom",
                                 "settings": {"domainStrategy": strategy}})
    config["routing"]["rules"].insert(0, {
        "type": "field", "domain": ["domain:" + x for x in helper.LEGACY_DOMAINS], "outboundTag": helper.TAG,
    })

    result = helper.transform_xray(config)

    assert result["outbounds"][-1]["streamSettings"]["sockopt"]["domainStrategy"] == "UseIPv6"
    assert result["routing"]["rules"][0]["domain"] == ["domain:" + x for x in helper.DOMAINS]
    assert helper.transform_xray(result) == result


def test_xray_refuses_to_override_existing_german_bridge():
    config = xray()
    config["outbounds"].append({"tag": helper.DE_TAG, "protocol": "vless"})
    config["inbounds"].append({"tag": helper.DE_SOCKS_TAG, "protocol": "socks"})
    config["routing"]["rules"].append({
        "type": "field", "inboundTag": [helper.DE_SOCKS_TAG], "outboundTag": helper.DE_TAG,
    })
    before = deepcopy(config)

    with pytest.raises(ValueError, match="legacy DE egress"):
        helper.transform_xray(config)

    assert config == before


@pytest.mark.parametrize("change", [
    lambda c: c.update(outbounds=[]),
    lambda c: c["outbounds"].append({"tag": helper.TAG, "protocol": "vless"}),
    lambda c: c["inbounds"].append({"tag": helper.TAG}),
    lambda c: c["routing"]["rules"].append({"outboundTag": helper.TAG}),
    lambda c: c["inbounds"][0].update(sniffing="unsupported"),
])
def test_xray_unsupported_or_conflicting_config_fails_without_mutation(change):
    config = xray()
    change(config)
    before = deepcopy(config)
    with pytest.raises(ValueError):
        helper.transform_xray(config)
    assert config == before


def test_hysteria_direct_mode6_preserves_default_credentials_and_acl():
    original = {"auth": {"type": "password", "password": "private-test-secret"},
        "listen": ":8443", "outbounds": [{"name": "default", "type": "direct", "direct": {"mode": "auto"}}],
        "acl": {"inline": ["reject(geoip:private)", "default(all)"]},
        "sniff": {"tcpPorts": "8080", "udpPorts": "all", "rewriteDomain": False}}
    before = deepcopy(original)
    result = helper.transform_hysteria(original)
    assert original == before
    assert result["outbounds"][0] == original["outbounds"][0]
    assert result["outbounds"][1] == {"name": helper.HYSTERIA_TAG, "type": "direct", "direct": {"mode": "6"}}
    assert result["acl"]["inline"][:len(helper.DOMAINS)] == [f"{helper.HYSTERIA_TAG}(suffix:{x})" for x in helper.DOMAINS]
    assert result["acl"]["inline"][len(helper.DOMAINS):] == original["acl"]["inline"]
    assert result["auth"] == original["auth"] and result["listen"] == original["listen"]
    assert result["sniff"] == {"enable": True, "tcpPorts": "8080,80,443", "udpPorts": "all", "rewriteDomain": False}
    assert helper.transform_hysteria(result) == result
    assert helper.transform_hysteria({})["outbounds"][0] == {"name": "direct", "type": "direct"}


def test_hysteria_migrates_existing_ipv6_bundle_and_expands_google_domains():
    config = {
        "outbounds": [
            {"name": "direct", "type": "direct"},
            {"name": helper.HYSTERIA_TAG, "type": "direct", "direct": {"mode": "4"}},
        ],
        "acl": {"inline": [
            *[f"{helper.HYSTERIA_TAG}(suffix:{domain})" for domain in helper.LEGACY_DOMAINS],
            "default(all)",
        ]},
    }

    result = helper.transform_hysteria(config)

    assert result["outbounds"][1]["direct"]["mode"] == "6"
    assert result["acl"]["inline"][:len(helper.DOMAINS)] == [
        f"{helper.HYSTERIA_TAG}(suffix:{domain})" for domain in helper.DOMAINS
    ]
    assert result["acl"]["inline"][-1] == "default(all)"
    assert helper.transform_hysteria(result) == result


def test_hysteria_refuses_to_override_existing_german_bridge():
    config = {
        "outbounds": [{"name": "direct", "type": "direct"},
                      {"name": helper.DE_HYSTERIA_TAG, "type": "socks5"}],
        "acl": {"inline": [f"{helper.DE_HYSTERIA_TAG}(suffix:google.com)"]},
    }

    with pytest.raises(ValueError, match="legacy DE egress"):
        helper.transform_hysteria(config)


@pytest.mark.parametrize("config", [
    {"acl": {"file": "private-acl.txt"}},
    {"acl": {"inline": ["gemini_direct_ipv6(all)"]}},
    {"outbounds": [{"name": "default", "type": "direct"}, {"name": helper.HYSTERIA_TAG, "type": "socks5"}]},
    {"sniff": {"tcpPorts": 443}},
])
def test_hysteria_conflicts_and_unsupported_configs_fail_closed(config):
    before = deepcopy(config)
    with pytest.raises(ValueError):
        helper.transform_hysteria(config)
    assert config == before


def test_cli_sanitizes_errors_and_does_not_overwrite(tmp_path):
    source, output = tmp_path / "source.json", tmp_path / "candidate.json"
    source.write_text(json.dumps(xray()))
    command = [sys.executable, str(MODULE_PATH), "xray", "--input", str(source), "--output", str(output)]
    first = subprocess.run(command, capture_output=True, text=True)
    assert first.returncode == 0 and "private-test-secret" not in first.stdout
    if os.name == "posix":
        assert stat.S_IMODE(output.stat().st_mode) == 0o600
    before = output.read_bytes()
    assert subprocess.run(command, capture_output=True).returncode != 0
    assert output.read_bytes() == before
    source.write_text('{"private-test-secret": INVALID')
    failed = subprocess.run(command, capture_output=True, text=True)
    assert failed.returncode != 0 and "private-test-secret" not in failed.stderr + failed.stdout
