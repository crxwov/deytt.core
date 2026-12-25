"""Canonical standard AmneziaWG configuration and validation helpers."""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict


STANDARD_AWG_ENDPOINT_HOST = "awg.deytt.space"
STANDARD_AWG_PORT = 51820
AWG_RELAY_PORTS = {
    ("awg.deytt.space", 51820): 51826, ("awg.deytt.space", 51823): 51827,
    ("it.deytt.space", 51824): 51828, ("it.deytt.space", 51825): 51829,
    ("us.deytt.space", 51824): 51834, ("us.deytt.space", 51825): 51835,
    ("ca.deytt.space", 51824): 51838, ("ca.deytt.space", 51825): 51839,
}
STANDARD_AWG_INTERFACE = "awg0"
STANDARD_AWG_MTU = 1280
STANDARD_AWG_PARAMS = OrderedDict((
    ("Jc", 4), ("Jmin", 40), ("Jmax", 70),
    ("S1", 17), ("S2", 11), ("S3", 0), ("S4", 0),
    ("H1", 0), ("H2", 0), ("H3", 0), ("H4", 0),
    ("I1", 3),
))
# The AWG userspace backend initializes omitted magic headers to the native
# WireGuard message types. Android's AWG builder requires all four values, so
# vpn:// payloads must spell out those defaults instead of sending four zeros
# (which awg-go rejects as overlapping ranges).
STANDARD_AWG_RUNTIME_HEADERS = OrderedDict((
    ("H1", "1"), ("H2", "2"), ("H3", "3"), ("H4", "4"),
))
STANDARD_AWG_PARAMS_TEXT = "\n".join(
    f"{key} = {value}" for key, value in STANDARD_AWG_PARAMS.items() if value
)

AWG31_MIN_PADDING = 12
AWG31_SHARED_KEYS = ("HeaderProtectionKey", "RandomTrailers")


def awg15_validation_errors(config_text: str) -> list[str]:
    """Validate standard 1.5 configuration structure and fields locally without SSH calls."""
    try:
        parsed = parse_awg_config(config_text)
    except Exception:
        return ["invalid syntax"]
    interface = parsed.get("interface", {})
    peer = parsed.get("peer", {})
    errors: list[str] = []
    if not interface.get("PrivateKey"):
        errors.append("missing PrivateKey")
    if not interface.get("Address"):
        errors.append("missing Address")
    if not peer.get("PublicKey"):
        errors.append("missing PublicKey")
    if not peer.get("Endpoint"):
        errors.append("missing Endpoint")
    return errors


def awg31_validation_errors(config_text: str) -> list[str]:
    """Validate only the 3.x wire-compatible fields, without exposing secrets."""
    interface = parse_awg_config(config_text)["interface"]
    errors: list[str] = []
    for key in ("S1", "S2", "S3", "S4"):
        try:
            value = int(interface.get(key, ""))
        except (TypeError, ValueError):
            value = 0
        if value < AWG31_MIN_PADDING:
            errors.append(f"config {key}")

    header_key = interface.get("HeaderProtectionKey", "")
    try:
        decoded = base64.b64decode(header_key, validate=True)
    except (binascii.Error, ValueError):
        decoded = b""
    if len(decoded) != 32:
        errors.append("config HeaderProtectionKey")

    for key in AWG31_SHARED_KEYS[1:] + ("DisableCookies",):
        if interface.get(key, "").strip().lower() not in {
            "true", "false", "on", "off", "0", "1",
        }:
            errors.append(f"config {key}")
    return errors


def parse_awg_config(config_text: str) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {"interface": {}, "peer": {}}
    current = ""
    for source_line in config_text.splitlines():
        line = source_line.strip()
        if line == "[Interface]":
            current = "interface"
            continue
        if line == "[Peer]":
            current = "peer"
            continue
        if current and "=" in line:
            key, value = line.split("=", 1)
            sections[current][key.strip()] = value.strip()
    return sections


def normalize_standard_awg_config(
    config_text: str,
    server_pubkey: str,
    endpoint_port: int = STANDARD_AWG_PORT,
    expected_params: dict[str, int] | None = None,
) -> str:
    parsed = parse_awg_config(config_text)
    interface = parsed["interface"]
    peer = parsed["peer"]
    if not interface.get("PrivateKey") or not interface.get("Address"):
        raise ValueError("AWG config is missing client identity")
    if not server_pubkey:
        raise ValueError("AWG server public key is empty")
    params = expected_params or STANDARD_AWG_PARAMS
    params_text = "\n".join(
        f"{key} = {value}" for key, value in params.items() if value
    )
    interface_lines = [
        "[Interface]",
        f"PrivateKey = {interface['PrivateKey']}",
        f"Address = {interface['Address']}",
        f"DNS = {interface.get('DNS', '1.1.1.1')}",
        f"MTU = {interface.get('MTU', '1280')}",
        params_text,
    ]
    peer_lines = [
        "[Peer]",
        f"PublicKey = {server_pubkey}",
        f"Endpoint = {STANDARD_AWG_ENDPOINT_HOST}:{endpoint_port}",
        f"AllowedIPs = {peer.get('AllowedIPs', '0.0.0.0/0')}",
        f"PersistentKeepalive = {peer.get('PersistentKeepalive', '25')}",
    ]
    return "\n".join(interface_lines + [""] + peer_lines)


def standard_awg_validation_errors(
    config_text: str,
    server_pubkey: str,
    live_params: dict[str, int],
    client_pubkey: str = "",
    live_allowed_ips: dict[str, str] | None = None,
    endpoint_port: int = STANDARD_AWG_PORT,
    expected_params: dict[str, int] | None = None,
    endpoint_host: str = STANDARD_AWG_ENDPOINT_HOST,
) -> list[str]:
    parsed = parse_awg_config(config_text)
    interface = parsed["interface"]
    peer = parsed["peer"]
    errors: list[str] = []
    if not interface.get("PrivateKey") or not interface.get("Address"):
        errors.append("client identity")
    if peer.get("Endpoint") != f"{endpoint_host}:{endpoint_port}":
        errors.append("endpoint")
    if peer.get("PublicKey") != server_pubkey:
        errors.append("server public key")
    for key, expected in (expected_params or STANDARD_AWG_PARAMS).items():
        raw_value = interface.get(key)
        try:
            config_value = 0 if raw_value is None and expected == 0 else int(raw_value)
        except (TypeError, ValueError):
            config_value = None
        if expected == 0 and raw_value is not None:
            config_value = None
        if config_value != expected:
            errors.append(f"config {key}")
        if int(live_params.get(key.lower(), 0)) != expected:
            errors.append(f"server {key}")
    if client_pubkey and live_allowed_ips is not None:
        expected_ip = interface.get("Address", "").split("/", 1)[0] + "/32"
        if live_allowed_ips.get(client_pubkey) != expected_ip:
            errors.append("server peer")
    return errors
