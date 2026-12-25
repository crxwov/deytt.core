"""Prepare selective Google egress candidates; never install or restart services.

The operator supplies one protected, self-contained VLESS outbound JSON object.
Native Xray validation and a real tunnel check remain deployment prerequisites.
"""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import stat
import uuid

TAG = "gemini-de-egress"
# Hysteria ACL outbound identifiers exclude hyphens.
HYSTERIA_TAG = "gemini_de_egress"
SOCKS_TAG = "gemini-de-socks"
PORT = 10869
DOMAINS = (
    "google.com",
    "googleapis.com",
    "gstatic.com",
    "googleusercontent.com",
    "ggpht.com",
    "google.dev",
    "googletagmanager.com",
    "google-analytics.com",
    "g.co",
    "goo.gle",
    "deepmind.google",
    "ai.google",
    "about.google",
    "googlemail.com",
    "googleadservices.com",
    "recaptcha.net",
)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_outbound(value):
    _require(isinstance(value, dict), "outbound must be an object")
    _require(value.get("protocol") == "vless", "only self-contained VLESS is supported")
    _require(not value.get("proxySettings"), "dependent outbound is unsupported")
    settings = value.get("settings", {})
    _require(isinstance(settings, dict), "invalid outbound settings")
    servers = settings.get("vnext", [])
    _require(isinstance(servers, list) and len(servers) == 1, "one VLESS server is required")
    server = servers[0]
    _require(isinstance(server, dict), "invalid VLESS server")
    _require(isinstance(server.get("address"), str) and bool(server["address"].strip()), "missing server address")
    _require(type(server.get("port")) is int and 1 <= server["port"] <= 65535, "invalid server port")
    users = server.get("users", [])
    _require(isinstance(users, list) and len(users) == 1 and isinstance(users[0], dict), "one VLESS user is required")
    try:
        uuid.UUID(users[0].get("id", ""))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid VLESS identity") from None
    _require(users[0].get("encryption", "none") == "none", "unsupported VLESS encryption")
    stream = value.get("streamSettings", {})
    _require(isinstance(stream, dict), "invalid stream settings")
    _require(stream.get("network", "tcp") in {"tcp", "raw", "ws", "xhttp", "grpc"}, "unsupported transport")
    security = stream.get("security")
    _require(security in {"tls", "reality"}, "secure VLESS transport required")
    secure = stream.get(security + "Settings", {})
    _require(isinstance(secure, dict) and bool(secure.get("serverName")), "server name required")
    _require(not secure.get("allowInsecure"), "insecure TLS is unsupported")
    if security == "reality":
        _require(bool(secure.get("publicKey") or secure.get("password")), "Reality public key required")
    result = deepcopy(value)
    result["tag"] = TAG
    return result


def _uses_port(value):
    if value is None:
        return False
    _require(isinstance(value, (str, int)) and not isinstance(value, bool), "unsupported inbound port")
    for item in str(value).split(","):
        limits = item.strip().split("-")
        _require(len(limits) in (1, 2) and all(x.isdigit() for x in limits), "unsupported inbound port")
        low, high = int(limits[0]), int(limits[-1])
        _require(1 <= low <= high <= 65535, "invalid inbound port")
        if low <= PORT <= high:
            return True
    return False


def transform_xray(config, outbound):
    _require(isinstance(config, dict), "Xray config must be an object")
    desired = validate_outbound(outbound)
    result = deepcopy(config)
    inbounds = result.setdefault("inbounds", [])
    outbounds = result.setdefault("outbounds", [])
    _require(isinstance(inbounds, list) and isinstance(outbounds, list) and bool(outbounds), "invalid Xray inbound/outbound inventory")
    _require(all(isinstance(x, dict) for x in inbounds + outbounds), "invalid Xray inventory entry")
    existing = [x for x in outbounds if x.get("tag") == TAG]
    _require(not existing or existing == [desired], "managed outbound conflict")
    _require(outbounds[0].get("tag") != TAG, "managed outbound cannot be default")
    if not existing:
        outbounds.append(desired)
    socks = {"tag": SOCKS_TAG, "listen": "127.0.0.1", "port": PORT, "protocol": "socks", "settings": {"auth": "noauth", "udp": True, "ip": "127.0.0.1"}}
    matched = [x for x in inbounds if x.get("tag") == SOCKS_TAG or _uses_port(x.get("port"))]
    _require(not matched or matched == [socks], "managed SOCKS tag/port conflict")
    if not matched:
        inbounds.append(socks)
    for inbound in inbounds:
        if inbound.get("protocol") not in {"vless", "trojan", "shadowsocks", "vmess"}:
            continue
        sniff = inbound.setdefault("sniffing", {})
        _require(isinstance(sniff, dict), "unsupported Xray sniffing")
        overrides = sniff.setdefault("destOverride", [])
        _require(isinstance(overrides, list) and all(isinstance(x, str) for x in overrides), "invalid sniff overrides")
        sniff["enabled"] = True
        for name in ("http", "tls", "quic"):
            if name not in overrides:
                overrides.append(name)
    routing = result.setdefault("routing", {})
    _require(isinstance(routing, dict), "invalid Xray routing")
    rules = routing.setdefault("rules", [])
    _require(isinstance(rules, list) and all(isinstance(x, dict) for x in rules), "invalid Xray rules")
    domains = {"type": "field", "domain": ["domain:" + x for x in DOMAINS], "outboundTag": TAG}
    bridge = {"type": "field", "inboundTag": [SOCKS_TAG], "outboundTag": TAG}
    managed = [x for x in rules if x.get("outboundTag") == TAG or SOCKS_TAG in x.get("inboundTag", [])]
    _require(not managed or managed == [bridge, domains], "managed routing conflict")
    routing["rules"] = [bridge, domains] + [x for x in rules if x not in managed]
    return result


def _merge_ports(value, required):
    if value is None:
        return required
    _require(isinstance(value, str), "unsupported sniff port selector")
    if value == "all":
        return value
    parts = [x.strip() for x in value.split(",") if x.strip()]
    for port in required.split(","):
        if port not in parts:
            parts.append(port)
    return ",".join(parts)


def transform_hysteria(config):
    _require(isinstance(config, dict), "Hysteria config must be an object")
    result = deepcopy(config)
    acl = result.setdefault("acl", {})
    _require(isinstance(acl, dict) and "file" not in acl, "file ACL is unsupported")
    rules = acl.setdefault("inline", [])
    _require(isinstance(rules, list) and all(isinstance(x, str) for x in rules), "invalid inline ACL")
    desired_rules = [f"{HYSTERIA_TAG}(suffix:{domain})" for domain in DOMAINS]
    managed = [x for x in rules if TAG in x or HYSTERIA_TAG in x]
    _require(not managed or managed == desired_rules, "managed ACL conflict")
    acl["inline"] = desired_rules + [x for x in rules if x not in managed]
    outbounds = result.setdefault("outbounds", [])
    _require(isinstance(outbounds, list) and all(isinstance(x, dict) for x in outbounds), "invalid Hysteria outbounds")
    if not outbounds:
        outbounds.append({"name": "direct", "type": "direct"})
    _require(not any(x.get("name") == TAG for x in outbounds), "invalid legacy Hysteria outbound identifier")
    _require(outbounds[0].get("name") != HYSTERIA_TAG, "managed outbound cannot be default")
    desired = {"name": HYSTERIA_TAG, "type": "socks5", "socks5": {"addr": f"127.0.0.1:{PORT}"}}
    existing = [x for x in outbounds if x.get("name") == HYSTERIA_TAG]
    _require(not existing or existing == [desired], "managed Hysteria outbound conflict")
    if not existing:
        outbounds.append(desired)
    sniff = result.setdefault("sniff", {})
    _require(isinstance(sniff, dict), "invalid Hysteria sniff config")
    sniff["enable"] = True
    sniff["tcpPorts"] = _merge_ports(sniff.get("tcpPorts"), "80,443")
    sniff["udpPorts"] = _merge_ports(sniff.get("udpPorts"), "443")
    return result


def read_protected_outbound(path):
    _require(not path.is_symlink(), "outbound symlink is unsupported")
    info = path.stat()
    _require(stat.S_ISREG(info.st_mode), "outbound must be a regular file")
    if os.name == "posix":
        _require(not info.st_mode & 0o077 and info.st_uid == os.getuid(), "outbound must be owner-only")
    return validate_outbound(json.loads(path.read_text(encoding="utf-8")))


def write_candidate(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("xray", "hysteria"))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--outbound", type=Path)
    args = parser.parse_args()
    try:
        if args.kind == "xray":
            _require(args.outbound is not None, "protected outbound required")
            result = transform_xray(json.loads(args.input.read_text(encoding="utf-8")), read_protected_outbound(args.outbound))
            content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        else:
            import yaml
            result = transform_hysteria(yaml.safe_load(args.input.read_text(encoding="utf-8")))
            content = yaml.safe_dump(result, sort_keys=False)
        write_candidate(args.output, content)
    except Exception:
        # Parser/library errors may contain raw configuration and credentials.
        parser.exit(1, "candidate=error; input unsupported, conflicting, unreadable or output exists\n")
    print("candidate=ok; native validation and data-plane verification required")


if __name__ == "__main__":
    main()
