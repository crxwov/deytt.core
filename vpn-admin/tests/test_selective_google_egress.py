"""Selective routing must preserve existing credentials and default traffic."""

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

MODULE_PATH = Path(__file__).parents[2] / "tools" / "selective_google_egress.py"
SPEC = importlib.util.spec_from_file_location("selective_google_egress", MODULE_PATH)
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)


def outbound():
    return {
        "tag": "operator-original",
        "protocol": "vless",
        "settings": {"vnext": [{"address": "de.example.test", "port": 443,
            "users": [{"id": "00000000-0000-4000-8000-000000000001", "encryption": "none"}]}]},
        "streamSettings": {"network": "xhttp", "security": "tls", "tlsSettings": {"serverName": "de.example.test"},
            "xhttpSettings": {"path": "/private-path", "mode": "auto"}},
    }


def xray():
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{"tag": "users", "protocol": "vless", "port": 8443,
            "settings": {"clients": [{"id": "existing-private-identity"}]},
            "sniffing": {"routeOnly": True, "destOverride": ["fakedns"], "domainsExcluded": ["private.example.test"]}},
            {"tag": "control", "protocol": "dokodemo-door", "port": 8080}],
        "outbounds": [{"tag": "direct", "protocol": "freedom"}, {"tag": "block", "protocol": "blackhole"}],
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "ip": ["geoip:private"], "outboundTag": "block"},
            {"type": "field", "domain": ["domain:example.test"], "outboundTag": "direct"}]},
    }


def test_xray_selective_precedence_defaults_secrets_and_idempotence():
    original, bridge = xray(), outbound()
    before, before_bridge = deepcopy(original), deepcopy(bridge)
    result = helper.transform_xray(original, bridge)
    assert original == before and bridge == before_bridge
    assert result["outbounds"][:2] == original["outbounds"]
    assert result["inbounds"][0]["settings"] == original["inbounds"][0]["settings"]
    assert result["inbounds"][1] == original["inbounds"][1]
    sniff = result["inbounds"][0]["sniffing"]
    assert sniff["routeOnly"] is True and sniff["domainsExcluded"] == ["private.example.test"]
    assert sniff["destOverride"] == ["fakedns", "http", "tls", "quic"]
    rules = result["routing"]["rules"]
    assert rules[0]["inboundTag"] == [helper.SOCKS_TAG]
    assert rules[1]["domain"] == ["domain:" + x for x in helper.DOMAINS]
    assert rules[2:] == original["routing"]["rules"]
    assert result["routing"]["domainStrategy"] == "AsIs"
    assert result["inbounds"][-1]["listen"] == "127.0.0.1"
    assert result["inbounds"][-1]["settings"]["udp"] is True
    assert helper.transform_xray(result, bridge) == result


def test_hysteria_preserves_first_egress_acl_and_credentials():
    original = {"auth": {"type": "password", "password": "private-original"},
        "outbounds": [{"name": "default-custom", "type": "direct", "direct": {"mode": "4"}}],
        "acl": {"inline": ["reject(geoip:private)", "default-custom(all)"], "geoUpdateInterval": "168h"},
        "sniff": {"timeout": "3s", "rewriteDomain": False, "tcpPorts": "8080", "udpPorts": "all"}}
    before = deepcopy(original)
    result = helper.transform_hysteria(original)
    assert original == before
    assert result["auth"] == original["auth"]
    assert result["outbounds"][0] == original["outbounds"][0]
    assert result["outbounds"][1]["socks5"]["addr"] == "127.0.0.1:10869"
    assert result["acl"]["inline"][:len(helper.DOMAINS)] == [f"{helper.HYSTERIA_TAG}(suffix:{x})" for x in helper.DOMAINS]
    assert result["outbounds"][1]["name"] == helper.HYSTERIA_TAG
    assert result["acl"]["inline"][len(helper.DOMAINS):] == original["acl"]["inline"]
    assert result["sniff"] == {"enable": True, "timeout": "3s", "rewriteDomain": False, "tcpPorts": "8080,80,443", "udpPorts": "all"}
    assert helper.transform_hysteria(result) == result


def test_hysteria_implicit_default_stays_direct():
    result = helper.transform_hysteria({"listen": ":443"})
    assert result["outbounds"][0] == {"name": "direct", "type": "direct"}
    assert result["sniff"] == {"enable": True, "tcpPorts": "80,443", "udpPorts": "443"}


def test_existing_xray_default_encryption_can_remain_omitted():
    value = outbound()
    del value["settings"]["vnext"][0]["users"][0]["encryption"]
    result = helper.validate_outbound(value)
    assert "encryption" not in result["settings"]["vnext"][0]["users"][0]


@pytest.mark.parametrize("bad", [None, {}, {"protocol": "freedom"}])
def test_bad_outbound_rejected(bad):
    with pytest.raises(ValueError):
        helper.transform_xray(xray(), bad)


@pytest.mark.parametrize("change", ["identity", "insecure", "dependent", "missing-reality-key"])
def test_unsafe_outbound_rejected(change):
    value = outbound()
    if change == "identity":
        value["settings"]["vnext"][0]["users"][0]["id"] = "invalid"
    elif change == "insecure":
        value["streamSettings"]["tlsSettings"]["allowInsecure"] = True
    elif change == "dependent":
        value["proxySettings"] = {"tag": "unavailable"}
    else:
        value["streamSettings"].update(security="reality", realitySettings={"serverName": "example.test"})
    with pytest.raises(ValueError):
        helper.validate_outbound(value)


@pytest.mark.parametrize("port", [10869, "10869", "10860-10880", "8000,10869"])
def test_existing_socket_conflict_rejected(port):
    value = xray()
    value["inbounds"].append({"tag": "existing", "port": port, "protocol": "socks"})
    with pytest.raises(ValueError):
        helper.transform_xray(value, outbound())


def test_changed_managed_credentials_fail_closed():
    value = helper.transform_xray(xray(), outbound())
    value["outbounds"][-1]["settings"]["vnext"][0]["address"] = "other.example.test"
    with pytest.raises(ValueError):
        helper.transform_xray(value, outbound())


@pytest.mark.parametrize("config", [
    {"acl": {"file": "/private/acl"}},
    {"acl": {"inline": [f"{helper.HYSTERIA_TAG}(all)"]}},
    {"acl": {"inline": [f"{helper.TAG}(suffix:google.com)"]}},
    {"outbounds": [{"name": helper.HYSTERIA_TAG, "type": "direct"}]},
    {"outbounds": [{"name": "default", "type": "direct"}, {"name": helper.HYSTERIA_TAG, "type": "http"}]},
    {"outbounds": [{"name": "default", "type": "direct"}, {"name": helper.TAG, "type": "socks5"}]},
    {"sniff": {"tcpPorts": [80, 443]}},
])
def test_hysteria_unsupported_config_rejected(config):
    with pytest.raises(ValueError):
        helper.transform_hysteria(config)


def test_cli_candidate_only_no_overwrite_or_secret_errors(tmp_path):
    source, protected, candidate = [tmp_path / x for x in ("source.json", "outbound.json", "candidate.json")]
    source.write_text(json.dumps(xray()))
    protected.write_text(json.dumps(outbound()))
    protected.chmod(0o600)
    command = [sys.executable, str(MODULE_PATH), "xray", "--input", str(source), "--output", str(candidate), "--outbound", str(protected)]
    completed = subprocess.run(command, capture_output=True, text=True)
    assert completed.returncode == 0
    assert "private" not in completed.stdout + completed.stderr
    assert json.loads(candidate.read_text())["outbounds"][-1]["tag"] == helper.TAG
    if os.name == "posix":
        assert stat.S_IMODE(candidate.stat().st_mode) == 0o600
    before = candidate.read_bytes()
    completed = subprocess.run(command, capture_output=True, text=True)
    assert completed.returncode == 1 and candidate.read_bytes() == before
    protected.write_text('{"secret": "private-do-not-print", INVALID')
    completed = subprocess.run(command, capture_output=True, text=True)
    assert completed.returncode == 1 and "private-do-not-print" not in completed.stderr


@pytest.mark.skipif(os.name != "posix", reason="POSIX owner-only input enforcement")
def test_protected_input_rejects_group_readable_file(tmp_path):
    path = tmp_path / "outbound.json"
    path.write_text(json.dumps(outbound()))
    path.chmod(0o640)
    with pytest.raises(ValueError):
        helper.read_protected_outbound(path)
