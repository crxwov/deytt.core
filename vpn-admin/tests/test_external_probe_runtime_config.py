"""Target inventory generation must not depend on secrets or private paths."""

import importlib.util
import json
from pathlib import Path

MODULE_PATH = (
    Path(__file__).parents[2] / "tools" / "external_probe" / "configure_runtime.py"
)
SPEC = importlib.util.spec_from_file_location("configure_external_probe", MODULE_PATH)
configure_external_probe = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(configure_external_probe)


def test_build_targets_includes_primary_and_every_complete_edge():
    targets = configure_external_probe.build_targets(
        {
            "HYSTERIA_ENDPOINT_HOST": "hy.example.test",
            "VLESS_TCP_TLS_ENDPOINT_HOST": "auto.example.test",
            "TROJAN_ENDPOINT_HOST": "tr.example.test",
            "EDGE_NODES_JSON": json.dumps(
                [
                    {
                        "label": "RU",
                        "hysteria_host": "hy-ru.example.test",
                        "vless_host": "vl-ru.example.test",
                        "vless_transport": "ws",
                        "trojan_host": "tr-ru.example.test",
                    },
                    {
                        "label": "DE",
                        "hysteria_host": "hy-de.example.test",
                        "vless_host": "vl-de.example.test",
                        "trojan_host": "tr-de.example.test",
                    },
                    {
                        "label": "FI",
                        "hysteria_host": "hy-fi.example.test",
                        "vless_host": "vl-fi.example.test",
                        "trojan_host": "tr-fi.example.test",
                    },
                    {
                        "label": "IT",
                        "hysteria_host": "hy-it.example.test",
                        "vless_host": "vl-it.example.test",
                        "trojan_host": "tr-it.example.test",
                    },
                ]
            ),
        }
    )
    assert [target["id"] for target in targets] == [
        "auto-vless",
        "primary-vless",
        "primary-trojan",
        "primary-hysteria",
        "edge-1-vless",
        "edge-1-trojan",
        "edge-1-hysteria",
        "edge-2-vless",
        "edge-2-trojan",
        "edge-2-hysteria",
        "edge-3-vless",
        "edge-3-trojan",
        "edge-3-hysteria",
        "edge-4-vless",
        "edge-4-trojan",
        "edge-4-hysteria",
    ]
    assert all(target["kind"] == "subscription" for target in targets)
    assert all("host" not in target and "port" not in target for target in targets)
    profiles = {target["id"]: target["profile"] for target in targets}
    assert profiles["auto-vless"] == "🇪🇺 автоподбор • ws"
    assert profiles["primary-vless"] == "🇳🇱 [🛰️]  nl • ws (stable)"
    assert profiles["edge-1-vless"] == "[⚡]  ru • ws (speed)"
    assert profiles["edge-4-vless"] == "[🛰️]  it • ws (stable)"


def test_build_targets_supports_primary_vless_transport_override():
    targets = configure_external_probe.build_targets(
        {
            "AUTO_PICK_TRANSPORT": "ws",
            "VLESS_TRANSPORT": "xhttp",
            "VLESS_PRIMARY_TRANSPORT": "ws",
            "EDGE_NODES_JSON": "[]",
        }
    )
    profiles = {target["id"]: target["profile"] for target in targets}

    assert profiles["auto-vless"] == "🇪🇺 автоподбор • ws"
    assert profiles["primary-vless"] == "🇳🇱 [🛰️]  nl • ws (stable)"
