"""Direct l3ap/2 routes for Connect subscriptions."""

from __future__ import annotations

import json
import os
from typing import Any

# Each region maps env prefix -> default server SNI.
# Real addresses, ports, hop ports and PSKs are injected strictly from runtime env.
L3AP_NODES = (
    ("FI", "fl.deytt.space"),
    ("DE", "de.deytt.space"),
    ("RU", "ru.deytt.space"),
    ("IT", "it.deytt.space"),
    ("PL", "pl.deytt.space"),
    ("CA", "ca.deytt.space"),
)


def _is_hex64(value: str) -> bool:
    if len(value) != 64:
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in value)


def _parse_hop_ports(raw: str) -> list[int]:
    ports: list[int] = []
    for item in raw.split(","):
        text = item.strip()
        if not text:
            continue
        try:
            port = int(text)
        except ValueError:
            continue
        if 1 <= port <= 65535 and port not in ports:
            ports.append(port)
    return ports


def _parse_tuning_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def add_l3ap_routes(config: dict[str, Any], *, is_connect: bool) -> None:
    """Populate `deytt.l3ap_routes` for Connect clients only.

    Keeping l3ap/2 under `deytt.l3ap_routes` preserves full compatibility with
    Happ, Hiddify, FlClash, and older Connect releases that do not know this
    outbound type. Routes are direct (not added to `deytt.route_hops`), so
    Connect displays them as `(speed)`.
    """
    if not is_connect or not isinstance(config, dict):
        return

    global_tuning = _parse_tuning_json(os.environ.get("DEYTT_L3AP_TUNING_JSON", ""))
    routes: dict[str, dict[str, Any]] = {}
    for region, default_sni in L3AP_NODES:
        prefix = f"DEYTT_L3AP_{region}_"
        server_addr = os.environ.get(prefix + "ADDR", "").strip()
        psk_hex = os.environ.get(prefix + "PSK", "").strip()
        if not server_addr or not _is_hex64(psk_hex):
            continue
        sni = os.environ.get(prefix + "SNI", "").strip() or default_sni
        tunnel_path = os.environ.get(prefix + "PATH", "").strip() or "/api/v1/sync"
        lane_mode = os.environ.get(prefix + "LANE", "").strip() or "auto"
        frag_raw = os.environ.get(prefix + "FRAG", "true").strip().lower()
        frag_enabled = frag_raw not in ("0", "false", "no", "off")
        hop_ports = _parse_hop_ports(os.environ.get(prefix + "HOP_PORTS", ""))
        region_tuning = _parse_tuning_json(os.environ.get(prefix + "TUNING_JSON", ""))
        tuning: dict[str, Any] = {}
        if global_tuning:
            tuning.update(global_tuning)
        if region_tuning:
            tuning.update(region_tuning)

        entry: dict[str, Any] = {
            "server_addr": server_addr,
            "server_name": sni,
            "psk_hex": psk_hex.lower(),
            "tunnel_path": tunnel_path,
            "lane_mode": lane_mode,
            "frag_enabled": frag_enabled,
        }
        if hop_ports:
            entry["hop_ports"] = hop_ports
        if tuning:
            entry["tuning"] = tuning
        routes[f"route:{region}:L3AP"] = entry

    if not routes:
        return

    deytt_ext = config.get("deytt")
    if not isinstance(deytt_ext, dict):
        deytt_ext = {}
        config["deytt"] = deytt_ext
    deytt_ext["l3ap_routes"] = routes
