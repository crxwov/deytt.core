"""Prepare same-node Google IPv6 candidates, without installing or restarting."""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path

TAG = "gemini-direct-ipv6"
HYSTERIA_TAG = "gemini_direct_ipv6"
DE_TAG = "gemini-de-egress"
DE_HYSTERIA_TAG = "gemini_de_egress"
DE_SOCKS_TAG = "gemini-de-socks"
LEGACY_DOMAINS = ("google.com", "googleapis.com", "gstatic.com", "googleusercontent.com", "ggpht.com")
DOMAINS = (
    *LEGACY_DOMAINS,
    "google.dev", "googletagmanager.com", "google-analytics.com", "g.co", "goo.gle",
    "deepmind.google", "ai.google", "about.google", "googlemail.com",
    "googleadservices.com", "recaptcha.net",
)
USER_PROTOCOLS = {"vless", "trojan", "vmess", "shadowsocks"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _inventory(config, key):
    values = config.get(key, [])
    _require(isinstance(values, list) and all(isinstance(x, dict) for x in values), "invalid inventory")
    return values


def transform_xray(config):
    _require(isinstance(config, dict), "Xray config must be an object")
    result = deepcopy(config)
    inbounds, outbounds = _inventory(result, "inbounds"), _inventory(result, "outbounds")
    _require(bool(outbounds), "default outbound required")
    _require(not any(x.get("tag") in {DE_TAG, DE_SOCKS_TAG} for x in inbounds + outbounds),
             "legacy DE egress bundle requires manual review")
    routing = result.get("routing", {})
    _require(isinstance(routing, dict), "invalid routing")
    current_rules = routing.get("rules", [])
    _require(isinstance(current_rules, list) and all(isinstance(x, dict) for x in current_rules),
             "invalid routing rules")
    _require(not any(x.get("outboundTag") == DE_TAG or
                     isinstance(x.get("inboundTag"), list) and DE_SOCKS_TAG in x["inboundTag"]
                     for x in current_rules), "legacy DE egress bundle requires manual review")
    _require(not any(x.get("tag") == TAG for x in inbounds), "managed tag conflict")
    desired = {
        "tag": TAG,
        "protocol": "freedom",
        "streamSettings": {"sockopt": {"domainStrategy": "UseIPv6"}},
    }
    existing = [x for x in outbounds if x.get("tag") == TAG]
    old = [
        {"tag": TAG, "protocol": "freedom", "settings": {"domainStrategy": strategy}}
        for strategy in ("UseIPv6", "UseIP", "ForceIPv4")
    ]
    _require(not existing or existing == [desired] or existing in ([x] for x in old), "managed outbound conflict")
    _require(outbounds[0].get("tag") != TAG, "managed outbound cannot be default")
    if existing:
        outbounds[:] = [desired if x.get("tag") == TAG else x for x in outbounds]
    else:
        outbounds.append(desired)
    routing = result.setdefault("routing", {})
    _require(isinstance(routing, dict), "invalid routing")
    rules = routing.setdefault("rules", [])
    _require(isinstance(rules, list) and all(isinstance(x, dict) for x in rules), "invalid routing rules")
    rule = {"type": "field", "domain": ["domain:" + x for x in DOMAINS], "outboundTag": TAG}
    managed = [x for x in rules if x.get("outboundTag") == TAG]
    legacy = {"type": "field", "domain": ["domain:" + x for x in LEGACY_DOMAINS], "outboundTag": TAG}
    _require(not managed or managed in ([rule], [legacy]), "managed routing conflict")
    routing["rules"] = [rule] + [x for x in rules if x not in managed]
    for inbound in inbounds:
        if inbound.get("protocol") not in USER_PROTOCOLS:
            continue
        sniff = inbound.setdefault("sniffing", {})
        _require(isinstance(sniff, dict), "invalid sniffing")
        overrides = sniff.setdefault("destOverride", [])
        _require(isinstance(overrides, list) and all(isinstance(x, str) for x in overrides), "invalid sniff overrides")
        sniff["enabled"] = True
        for name in ("http", "tls", "quic"):
            if name not in overrides:
                overrides.append(name)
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
    _require(not any(DE_TAG in x or DE_HYSTERIA_TAG in x for x in rules),
             "legacy DE egress bundle requires manual review")
    desired_rules = [f"{HYSTERIA_TAG}(suffix:{domain})" for domain in DOMAINS]
    managed = [x for x in rules if HYSTERIA_TAG in x]
    legacy_rules = [f"{HYSTERIA_TAG}(suffix:{domain})" for domain in LEGACY_DOMAINS]
    _require(not managed or managed in (desired_rules, legacy_rules), "managed ACL conflict")
    acl["inline"] = desired_rules + [x for x in rules if x not in managed]
    outbounds = result.setdefault("outbounds", [])
    _inventory(result, "outbounds")
    _require(not any(x.get("name") in {DE_TAG, DE_HYSTERIA_TAG} for x in outbounds),
             "legacy DE egress bundle requires manual review")
    if not outbounds:
        outbounds.append({"name": "direct", "type": "direct"})
    _require(outbounds[0].get("name") != HYSTERIA_TAG, "managed outbound cannot be default")
    desired = {"name": HYSTERIA_TAG, "type": "direct", "direct": {"mode": "6"}}
    existing = [x for x in outbounds if x.get("name") == HYSTERIA_TAG]
    old = {"name": HYSTERIA_TAG, "type": "direct", "direct": {"mode": "4"}}
    _require(not existing or existing in ([desired], [old]), "managed Hysteria outbound conflict")
    if existing:
        outbounds[:] = [desired if x.get("name") == HYSTERIA_TAG else x for x in outbounds]
    else:
        outbounds.append(desired)
    sniff = result.setdefault("sniff", {})
    _require(isinstance(sniff, dict), "invalid sniff config")
    sniff["enable"] = True
    sniff["tcpPorts"] = _merge_ports(sniff.get("tcpPorts"), "80,443")
    sniff["udpPorts"] = _merge_ports(sniff.get("udpPorts"), "443")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("xray", "hysteria"))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.kind == "xray":
            result = transform_xray(json.loads(args.input.read_text(encoding="utf-8")))
            content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        else:
            import yaml
            result = transform_hysteria(yaml.safe_load(args.input.read_text(encoding="utf-8")))
            content = yaml.safe_dump(result, sort_keys=False)
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
    except Exception:
        parser.exit(1, "candidate=error; unsupported input, managed conflict or output unavailable\n")
    print("candidate=ok; native and authenticated same-node verification required")


if __name__ == "__main__":
    main()
