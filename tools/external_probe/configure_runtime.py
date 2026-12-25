#!/usr/bin/env python3
"""Create a safe external-probe target inventory from public VPN settings."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
TARGET_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,119}$")
AWG_COUNTRY_FLAGS = {
    "de": "🇩🇪",
    "fi": "🇫🇮",
    "it": "🇮🇹",
    "nl": "🇳🇱",
    "ru": "🇷🇺",
}
TUIC_ROUTES = (
    ("nl", "Нидерланды", "tr-nl.deytt.space", 18444),
    ("de", "Германия", "203.0.113.10", 8444),
)


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            v = value.strip()
            if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
                v = v[1:-1]
            values[key.strip()] = v
    return values


def _host(values: dict[str, str], *keys: str) -> str:
    for key in keys:
        value = values.get(key, "").strip()
        if value:
            return value
    return ""


def _port(values: dict[str, str], key: str, default: int) -> int:
    try:
        port = int(values.get(key, str(default)))
    except ValueError:
        return default
    return port if 1 <= port <= 65535 else default


def _short_region_label(label: str) -> str:
    """Match the canonical labels emitted by vpn-admin's Happ generator."""
    clean_label = label.strip()
    indicators = [char for char in clean_label if 0x1F1E6 <= ord(char) <= 0x1F1FF]
    if len(indicators) >= 2:
        code = "".join(
            chr(ord(char) - 0x1F1E6 + ord("a")) for char in indicators[:2]
        )
        return f"{''.join(indicators[:2])} {code}"
    return clean_label.lower()


def _transport_label(value: str, default: str = "xhttp") -> str:
    return (value or default).strip().lower().replace("_", "-")


def _add_awg_targets(
    targets: list[dict[str, Any]], values: dict[str, str]
) -> None:
    for version, key in (("15", "AWG15_SERVERS_JSON"), ("31", "AWG31_SERVERS_JSON")):
        raw = values.get(key, "").strip()
        if not raw:
            continue
        try:
            servers = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{key} is invalid") from exc
        if not isinstance(servers, list):
            raise ValueError(f"{key} must be a list")
        for server in servers:
            if not isinstance(server, dict):
                raise ValueError("AWG server entry must be an object")
            region_id = str(server.get("id", "")).strip().lower()
            target_id = f"awg{version}-{region_id}"
            if not region_id or not TARGET_ID_PATTERN.fullmatch(target_id):
                raise ValueError("AWG server entry has an invalid id")
            if any(target["id"] == target_id for target in targets):
                raise ValueError("duplicate external probe target id")
            short_label = str(server.get("short_label") or region_id).strip().lower()
            flag = AWG_COUNTRY_FLAGS.get(short_label, "")
            country = str(server.get("label") or region_id.upper()).strip()
            targets.append(
                {
                    "id": target_id,
                    "label": f"{flag} {short_label} • amneziawg {version}".strip(),
                    "server": country,
                    "protocol": f"AmneziaWG {version}",
                    "kind": "awg",
                    "profile": target_id,
                }
            )


def build_targets(values: dict[str, str]) -> list[dict[str, Any]]:
    """Describe every URI in the fixed Happ layout, without exposing secrets."""
    targets: list[dict[str, Any]] = []
    auto_transport = _transport_label(values.get("AUTO_PICK_TRANSPORT", "ws"))
    regional_transport = _transport_label(values.get("VLESS_TRANSPORT", "ws"))
    primary_transport = _transport_label(
        values.get("VLESS_PRIMARY_TRANSPORT", regional_transport)
    )

    def add(
        target_id: str,
        label: str,
        server: str,
        protocol: str,
        profile: str,
    ) -> None:
        if profile:
            targets.append(
                {
                    "id": target_id,
                    "label": label,
                    "server": server,
                    "protocol": protocol,
                    "kind": "subscription",
                    "profile": profile,
                }
            )

    add(
        "auto-vless",
        "автоподбор",
        "основной",
        f"VLESS / {auto_transport.upper()}",
        f"🇪🇺 автоподбор • {auto_transport}",
    )
    add(
        "primary-vless",
        "VLESS",
        "основной",
        f"VLESS / {primary_transport.upper()}",
        f"🇳🇱 [🛰️]  nl • {primary_transport} (stable)",
    )
    add(
        "primary-trojan",
        "Trojan",
        "основной",
        "Trojan",
        "🇳🇱 [🛰️]  nl • trojan (stable)",
    )
    add(
        "primary-hysteria",
        "Hysteria",
        "основной",
        "Hysteria 2",
        "🇳🇱 [⚡]  nl • hysteria (speed)",
    )

    try:
        edges = json.loads(values.get("EDGE_NODES_JSON", "[]"))
    except json.JSONDecodeError as exc:
        raise ValueError("EDGE_NODES_JSON is invalid") from exc
    if not isinstance(edges, list):
        raise ValueError("EDGE_NODES_JSON must be a list")
    for index, edge in enumerate(edges, start=1):
        if not isinstance(edge, dict):
            raise ValueError("edge entry must be an object")
        server = str(edge.get("label", f"edge {index}")).strip() or f"edge {index}"
        prefix = f"edge-{index}"
        short_label = _short_region_label(server)
        edge_transport = _transport_label(
            str(edge.get("vless_transport", regional_transport))
        )
        flag, sep, code = short_label.partition(" ")
        code_part = code if sep else short_label
        flag_part = f"{flag} " if sep else ""
        is_direct = (code_part.lower() == "ru")
        edge_icon = "[⚡]" if is_direct else "[🛰️]"
        edge_mode = "speed" if is_direct else "stable"
        add(
            f"{prefix}-vless",
            "VLESS",
            server,
            f"VLESS / {edge_transport.upper()}",
            f"{flag_part}{edge_icon}  {code_part} • {edge_transport} ({edge_mode})",
        )
        add(
            f"{prefix}-trojan",
            "Trojan",
            server,
            "Trojan",
            f"{flag_part}{edge_icon}  {code_part} • trojan ({edge_mode})",
        )
        add(
            f"{prefix}-hysteria",
            "Hysteria",
            server,
            "Hysteria 2",
            f"{flag_part}[⚡]  {code_part} • hysteria (speed)",
        )
    tuic_uuid = values.get("TUIC_UUID", "").strip()
    tuic_password = values.get("TUIC_PASSWORD", "").strip()
    if bool(tuic_uuid) != bool(tuic_password):
        raise ValueError("TUIC credentials are incomplete")
    if tuic_uuid:
        for region, country, _server, _port in TUIC_ROUTES:
            add(
                f"tuic-{region}",
                "TUIC",
                country,
                "TUIC",
                f"🇳🇱 nl • tuic" if region == "nl" else f"🇩🇪 de • tuic",
            )
    _add_awg_targets(targets, values)
    if not targets:
        raise ValueError("no public probe targets were found")
    return targets


def write_values(path: Path, updates: dict[str, str]) -> None:
    original = path.read_text(encoding="utf-8")
    lines = original.splitlines()
    remaining = dict(updates)
    rendered = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in remaining and not line.lstrip().startswith("#"):
            rendered.append(f"{key}={remaining.pop(key)}")
        else:
            rendered.append(line)
    rendered.extend(f"{key}={value}" for key, value in remaining.items())
    temporary = path.with_suffix(path.suffix + ".external-probe.tmp")
    temporary.write_text("\n".join(rendered) + "\n", encoding="utf-8")
    temporary.chmod(path.stat().st_mode)
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", type=Path, required=True)
    args = parser.parse_args()
    token = os.environ.get("PROBE_TOKEN", "").strip()
    if not TOKEN_PATTERN.fullmatch(token):
        raise SystemExit("PROBE_TOKEN must be a generated 32+ character token")
    targets = build_targets(read_env(args.env))
    write_values(
        args.env,
        {
            "EXTERNAL_PROBE_TOKEN": token,
            "EXTERNAL_PROBE_TARGETS_JSON": json.dumps(
                targets, ensure_ascii=False, separators=(",", ":")
            ),
            "EXTERNAL_PROBE_STALE_AFTER_SECONDS": "60",
        },
    )
    print(f"configured_targets={len(targets)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
