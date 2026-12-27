#!/usr/bin/env python3
"""Validate every generated Happ data-plane row without printing credentials."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from urllib.parse import parse_qs, unquote, urlsplit

from app._protocols.connections.happ import HAPP_COUNTRY_ORDER
from app.config import settings
from app.protocols import ProtocolManager


SCHEME_NAMES = {"vless": "vless", "trojan": "trojan", "hy2": "hysteria"}


def validate_subscription(text: str) -> Counter[str]:
    supported_edges: dict[str, dict] = {}
    for edge in ProtocolManager._get_additional_edge_nodes():
        short_label = ProtocolManager._short_region_label(str(edge.get("label", "")))
        region_code = short_label.rsplit(" ", 1)[-1]
        if region_code == "pl" or region_code not in HAPP_COUNTRY_ORDER or region_code in supported_edges:
            continue
        supported_edges[region_code] = edge
    edges = list(supported_edges.values())
    uris = [
        line.strip() for line in text.splitlines()
        if line.strip() and urlsplit(line.strip()).scheme in SCHEME_NAMES
    ]
    counts = Counter(SCHEME_NAMES[urlsplit(uri).scheme] for uri in uris)

    expected = Counter({
        "vless": 2 + len(edges),
        "trojan": 1 + len(edges),
        "hysteria": 1 + len(edges),
    })

    errors: list[str] = []
    actual_names = [unquote(urlsplit(uri).fragment) for uri in uris]
    lte_count = actual_names.count("🇪🇺 lte • белые списки")
    if lte_count > 1:
        errors.append(f"personal LTE profile count is {lte_count}, expected at most 1")
    expected["vless"] += lte_count
    if counts != expected:
        errors.append(f"protocol counts {dict(counts)} != {dict(expected)}")

    xhttp_routes = settings.vless_xhttp_routes
    expected_names = [ProtocolManager._auto_pick_profile_name(
        "xhttp" if "auto" in xhttp_routes else settings.auto_pick_transport
    )]
    expected_xhttp = {expected_names[0]: xhttp_routes["auto"]} if "auto" in xhttp_routes else {}
    regions = [
        # Зеркало генератора: у primary PL-строки транспорт — primary-настройка.
        ("🇵🇱 pl", settings.vless_primary_transport or settings.vless_transport, settings.hysteria_primary_front_host.strip()),
        *((
            ProtocolManager._short_region_label(edge["label"]),
            edge.get("vless_transport", settings.vless_transport),
            str(edge.get("hysteria_front_host", "")).strip(),
        ) for edge in edges),
    ]
    regions.sort(key=lambda region: HAPP_COUNTRY_ORDER.index(region[0].rsplit(" ", 1)[-1]))
    for label, regional_transport, hysteria_front_host in regions:
        flag, sep, code = label.partition(" ")
        code_part = code if sep else label
        flag_part = f"{flag} " if sep else ""
        display_code = "usa" if code_part == "us" else code_part
        xhttp_route = xhttp_routes.get(code_part)
        vless_name = ProtocolManager._regional_vless_profile_name(
            label, "xhttp" if xhttp_route else str(regional_transport),
        )
        if xhttp_route:
            expected_xhttp[vless_name] = xhttp_route
        hysteria_cascaded = code_part.lower() != "ru" and bool(hysteria_front_host)
        hysteria_icon = "[🛰️]" if hysteria_cascaded else "[⚡]"
        hysteria_mode = "stable" if hysteria_cascaded else "speed"
        expected_names.extend([
            vless_name,
            ProtocolManager._regional_trojan_profile_name(label),
            f"{flag_part}{hysteria_icon}  {display_code} • hysteria ({hysteria_mode})",
        ])
    if lte_count:
        expected_names.insert(1, "🇪🇺 lte • белые списки")
    if actual_names != expected_names:
        errors.append(f"profile order {actual_names!r} != {expected_names!r}")

    for uri in uris:
        parsed = urlsplit(uri)
        query = parse_qs(parsed.query)
        xhttp_route = expected_xhttp.get(unquote(parsed.fragment))
        if xhttp_route and (
            (parsed.hostname, parsed.port) != (xhttp_route.host, xhttp_route.port)
            or query.get("type") != ["xhttp"] or query.get("security") != ["tls"]
            or query.get("sni") != [xhttp_route.sni] or query.get("host") != [xhttp_route.sni]
            or query.get("path") != [settings.vless_xhttp_path]
            or any(key in query for key in ("flow", "pbk", "sid", "allowInsecure"))
        ):
            errors.append("vless: unexpected XHTTP route parameters")
        if not parsed.hostname:
            errors.append(f"{parsed.scheme}: missing hostname")
        if unquote(parsed.fragment) == "🇪🇺 lte • белые списки":
            if query.get("type") != ["xhttp"] or query.get("security") != ["tls"]:
                errors.append("lte: invalid type or security")
            if query.get("mode") != ["packet-up"]:
                errors.append("lte: invalid mode")
            if not query.get("extra"):
                errors.append("lte: missing extra")
            continue
        if parsed.scheme == "vless":
            transport = query.get("type", [""])[0]
            if transport == "tcp":
                if query.get("security") == ["reality"]:
                    # Reality без pbk клиент подключает соединение, но трафик не несёт.
                    required = {"type": "tcp", "security": "reality"}
                    reality_flow = settings.auto_pick_reality_flow.strip()
                    if reality_flow:
                        required["flow"] = reality_flow
                    elif query.get("flow"):
                        errors.append("vless: unexpected flow for reality")
                    if not query.get("pbk"):
                        errors.append("vless: reality without pbk")
                else:
                    required = {"type": "tcp", "security": "tls"}
            elif transport == "xhttp":
                required = {
                    "type": "xhttp",
                    "security": "tls",
                    "alpn": "h2",
                    "mode": xhttp_route.mode if xhttp_route else "auto",
                }
            elif transport == "ws":
                required = {
                    "type": "ws",
                    "security": "tls",
                    "alpn": "http/1.1",
                }
            else:
                errors.append("vless: invalid type")
                required = {}
            for key, value in required.items():
                if query.get(key) != [value]:
                    errors.append(f"vless: invalid {key}")
            if not query.get("sni"):
                errors.append("vless: missing sni")
            if transport in {"xhttp", "ws"} and not query.get("path"):
                errors.append("vless: missing path")
            if transport == "ws" and not query.get("host"):
                errors.append("vless: missing host")
        elif parsed.scheme == "trojan":
            required = {"type": "ws", "security": "tls", "alpn": "http/1.1"}
            for key, value in required.items():
                if query.get(key) != [value]:
                    errors.append(f"trojan: invalid {key}")
            if not query.get("sni") or not query.get("host") or not query.get("path"):
                errors.append("trojan: missing sni, host, or path")
        elif parsed.scheme == "hy2":
            if not query.get("sni"):
                errors.append("hysteria: missing sni")
            if bool(query.get("obfs")) != bool(query.get("obfs-password")):
                errors.append("hysteria: incomplete obfs parameters")

    if errors:
        raise ValueError("; ".join(errors))
    return counts


def main() -> None:
    argparse.ArgumentParser().parse_args()
    try:
        counts = validate_subscription(sys.stdin.read())
    except ValueError as exc:
        print(f"happ_subscription=invalid reason={exc}", file=sys.stderr)
        raise SystemExit(1) from None
    print(
        "happ_subscription=ok "
        f"vless={counts['vless']} trojan={counts['trojan']} hysteria={counts['hysteria']}"
    )


if __name__ == "__main__":
    main()
