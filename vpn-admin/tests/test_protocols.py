"""Тесты генерации конфигураций VPN-протоколов."""

import base64
import json
import zlib
import pytest
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

from app.config import settings
from app.awg_config import awg15_validation_errors, awg31_validation_errors
from app.protocols import ProtocolManager


def _decode_vpn_key(value: str) -> dict:
    payload = value.removeprefix("vpn://")
    payload += "=" * (-len(payload) % 4)
    compressed = base64.urlsafe_b64decode(payload)
    decoded = zlib.decompress(compressed[4:])
    assert int.from_bytes(compressed[:4], "big") == len(decoded)
    return json.loads(decoded)


def _configure_fixed_happ(monkeypatch, edges: list[dict]) -> None:
    monkeypatch.setattr(settings, "happ_hysteria_profile", "apple_proxy")
    monkeypatch.setattr(settings, "happ_auto_pick_host", "auto.example.com")
    monkeypatch.setattr(settings, "trojan_endpoint_host", "tr-nl.example.com")
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "hysteria_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_front_host", "")
    monkeypatch.setattr(settings, "hysteria_primary_sni_host", "")
    monkeypatch.setattr(settings, "hysteria_primary_port_override", 0)
    monkeypatch.setattr(settings, "hysteria_primary_include_cert_pin", True)
    monkeypatch.setattr(settings, "hysteria_primary_include_obfs", True)
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "vless_cdn_host", "nl.example.com")
    monkeypatch.setattr(settings, "auto_pick_transport", "xhttp")
    monkeypatch.setattr(settings, "vless_transport", "xhttp")
    monkeypatch.setattr(settings, "vless_primary_transport", "")
    monkeypatch.setattr(settings, "hysteria_edge_obfs_enabled", False)
    monkeypatch.setattr(settings, "hysteria_obfs_password", "")
    monkeypatch.setattr(settings, "hysteria_cert_pin_sha256", "ab" * 32)
    monkeypatch.setattr(settings, "edge_nodes_json", json.dumps(edges))


def _fixed_happ_edges() -> list[dict]:
    """Return all required edge regions and the unique RU+DE chain."""
    return [
        {
            "label": "🇷🇺",
            "hysteria_host": "ru.example.com",
            "vless_host": "ru.example.com",
            "trojan_host": "tr-ru.example.com",
            "chain_trojan_host": "tr-chain.example.com",
            "chain_trojan_path": "/ru-de",
        },
        {
            "label": "🇩🇪",
            "hysteria_host": "de.example.com",
            "vless_host": "de.example.com",
            "trojan_host": "tr-de.example.com",
        },
        {
            "label": "🇫🇮",
            "hysteria_host": "fi.example.com",
            "vless_host": "fi.example.com",
            "trojan_host": "tr-fi.example.com",
        },
        {
            "label": "🇮🇹",
            "hysteria_host": "it.example.com",
            "vless_host": "it.example.com",
            "trojan_host": "tr-it.example.com",
        },
    ]


def test_happ_can_front_one_region_vless_through_working_https_vhost(monkeypatch):
    edges = _fixed_happ_edges()
    edges[0]["vless_front_host"] = "tr-ru.example.com"
    edges[0]["vless_transport"] = "ws"
    _configure_fixed_happ(monkeypatch, edges)

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    ru_vless = next(
        uri for uri in uris
        if unquote(urlsplit(uri).fragment) == "🇷🇺 [⚡]  ru • ws (speed)"
    )
    parsed = urlsplit(ru_vless)
    query = parse_qs(parsed.query)

    assert parsed.hostname == "tr-ru.example.com"
    assert query["sni"] == ["tr-ru.example.com"]
    assert query["type"] == ["ws"]
    assert query["alpn"] == ["http/1.1"]
    assert query["path"] == [settings.vless_ws_path]


def test_happ_xhttp_routes_preserve_catalog_order_and_other_profiles(monkeypatch):
    from app.config import VlessXhttpRoute
    from app.scripts.verify_happ_subscription import validate_subscription

    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "auto_pick_transport", "ws")
    monkeypatch.setattr(settings, "vless_transport", "ws")
    manager = ProtocolManager()
    args = ("client", "nl.example.com", [_happ_profile()], "subscription-token")
    previous = manager.generate_happ_country_uris(*args)

    routes = {
        "auto": {"host": "multi.deytt.space", "sni": "auto.deytt.space"},
        "nl": {"host": "tr-nl.deytt.space", "sni": "deytt.space", "port": 18443},
        "ru": {"host": "ru.deytt.space", "sni": "auto.deytt.space"},
        "de": {"host": "ru.deytt.space", "sni": "de.deytt.space", "port": 18465, "mode": "packet-up"},
        "fi": {"host": "ru.deytt.space", "sni": "fl.deytt.space", "port": 18466},
    }
    monkeypatch.setattr(settings, "vless_xhttp_routes", {
        key: VlessXhttpRoute(**route) for key, route in routes.items()
    })
    migrated = manager.generate_happ_country_uris(*args)
    validate_subscription("\n".join(migrated))

    assert len(migrated) == len(previous) == 16
    selected = {0: routes["auto"], 1: routes["de"], 4: routes["fi"], 13: routes["ru"]}
    for index, uri in enumerate(migrated):
        if index not in selected:
            assert uri == previous[index]
            continue
        route = selected[index]
        parsed = urlsplit(uri)
        assert (parsed.hostname, parsed.port) == (route["host"], route.get("port", 443))
        assert parsed.username == urlsplit(previous[index]).username
        assert parse_qs(parsed.query) == {
            "type": ["xhttp"], "security": ["tls"], "encryption": ["none"],
            "sni": [route["sni"]], "host": [route["sni"]], "alpn": ["h2"],
            "fp": ["firefox"], "path": [settings.vless_xhttp_path], "mode": [route.get("mode", "auto")],
        }


def test_fixed_happ_layout_rejects_invalid_edge_vless_transport(monkeypatch):
    edges = _fixed_happ_edges()
    edges[0]["vless_transport"] = "grpc"
    _configure_fixed_happ(monkeypatch, edges)

    with pytest.raises(ValueError, match="invalid VLESS transport"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def test_regional_ws_relay_preserves_catalog_credentials_and_hysteria(monkeypatch):
    edges = _fixed_happ_edges()
    finland = next(edge for edge in edges if edge["label"] == "🇫🇮")
    finland["vless_transport"] = "ws"
    _configure_fixed_happ(monkeypatch, edges)
    manager = ProtocolManager()
    args = ("client", "nl.example.com", [_happ_profile()], "subscription-token")
    before = manager.generate_happ_country_uris(*args)
    finland.update({
        "vless_front_host": "nl.example.com",
        "vless_ws_path": "/api/v2/fi-vless-events",
        "trojan_host": "nl.example.com",
        "trojan_ws_path": "/api/v2/fi-socket-events",
    })
    monkeypatch.setattr(settings, "edge_nodes_json", json.dumps(edges))
    after = manager.generate_happ_country_uris(*args)

    assert len(after) == len(before)
    for old_uri, new_uri in zip(before, after):
        old, new = urlsplit(old_uri), urlsplit(new_uri)
        assert old.fragment == new.fragment
        if "fi •" not in unquote(old.fragment) or old.scheme not in {"vless", "trojan"}:
            assert new_uri == old_uri
            continue
        assert new.username == old.username
        assert new.hostname == "nl.example.com"
        query = parse_qs(new.query)
        assert query["sni"] == ["nl.example.com"]
        path = "fi-vless-events" if new.scheme == "vless" else "fi-socket-events"
        assert query["path"] == [f"/api/v2/{path}"]


def test_happ_feed_overlay_routes_de_and_fi_without_changing_order(monkeypatch):
    edges = _fixed_happ_edges()
    for edge in edges:
        if edge["label"] in {"🇩🇪", "🇫🇮"}:
            edge["vless_transport"] = "ws"
    _configure_fixed_happ(monkeypatch, edges)
    monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
    manager = ProtocolManager()
    args = ("client", "nl.example.com", [_happ_profile()], "subscription-token")
    before = manager.generate_happ_country_uris(*args)
    overrides = {
        "DE": {
            "tcp_relay_host": "relay.example.com",
            "tcp_relay_port": 18465,
            "trojan_host": "de-ingress.example.com",
            "hysteria_front_host": "relay.example.com",
            "hysteria_sni_host": "de.example.com",
            "hysteria_port_overrides": {"apple_proxy": "18465"},
        },
        "FI": {
            "tcp_relay_host": "relay.example.com",
            "tcp_relay_port": 18466,
            "hysteria_front_host": "relay.example.com",
            "hysteria_sni_host": "fi.example.com",
            "hysteria_port_overrides": {"apple_proxy": "18466"},
        },
    }
    monkeypatch.setattr(
        settings, "subscription_route_overrides_json", json.dumps(overrides),
    )
    after = manager.generate_happ_country_uris(*args)
    monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
    after_reset = manager.generate_happ_country_uris(*args)

    assert [
        unquote(urlsplit(uri).fragment) for uri in after
        if "de •" not in unquote(urlsplit(uri).fragment) and "fi •" not in unquote(urlsplit(uri).fragment)
    ] == [
        unquote(urlsplit(uri).fragment) for uri in before
        if "de •" not in unquote(urlsplit(uri).fragment) and "fi •" not in unquote(urlsplit(uri).fragment)
    ]
    assert len(after) == len(before)
    assert after_reset == before
    for old_uri, new_uri in zip(before, after):
        profile_name = unquote(urlsplit(old_uri).fragment)
        if "de •" not in profile_name and "fi •" not in profile_name:
            assert new_uri == old_uri
        assert urlsplit(new_uri).scheme == urlsplit(old_uri).scheme
        assert urlsplit(new_uri).username == urlsplit(old_uri).username
    for code, origin, port in (
        ("de", "de.example.com", 18465),
        ("fi", "fi.example.com", 18466),
    ):
        by_fragment = {
            unquote(urlsplit(uri).fragment): urlsplit(uri) for uri in after
        }
        vless = by_fragment[f"🇩🇪 [🛰️]  de • ws (stable)" if code == "de" else "🇫🇮 [🛰️]  fi • ws (stable)"]
        trojan = by_fragment[f"🇩🇪 [🛰️]  de • trojan (stable)" if code == "de" else "🇫🇮 [🛰️]  fi • trojan (stable)"]
        hysteria = by_fragment[f"🇩🇪 [🛰️]  de • hysteria (stable)" if code == "de" else "🇫🇮 [🛰️]  fi • hysteria (stable)"]

        assert (vless.hostname, vless.port) == ("relay.example.com", port)
        assert parse_qs(vless.query)["sni"] == [origin]
        assert parse_qs(vless.query)["host"] == [origin]
        assert (trojan.hostname, trojan.port) == ("relay.example.com", port)
        trojan_host = "de-ingress.example.com" if code == "de" else "tr-fi.example.com"
        assert parse_qs(trojan.query)["sni"] == [trojan_host]
        assert parse_qs(trojan.query)["host"] == [trojan_host]
        assert (hysteria.hostname, hysteria.port) == ("relay.example.com", port)
        assert parse_qs(hysteria.query)["sni"] == [origin]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"RU": {"tcp_relay_host": "relay.example.com", "tcp_relay_port": 18465}}, "only DE and FI"),
        ({"DE": {"tcp_relay_host": "relay.example.com", "tcp_relay_port": 0}}, "between 1 and 65535"),
        ({"DE": {"tcp_relay_host": "relay.example.com"}}, "configured together"),
        ({"DE": {"hysteria_front_host": "relay.example.com", "hysteria_port_overrides": {"other": "18465"}}}, "active Happ profile"),
    ],
)
def test_happ_feed_overlay_rejects_unsupported_or_incomplete_routes(
    monkeypatch, tmp_path, overrides, message,
):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "edge_registry_path", tmp_path / "edge-nodes.json")
    monkeypatch.setattr(
        settings, "subscription_route_overrides_json", json.dumps(overrides),
    )

    with pytest.raises(ValueError, match=message):
        ProtocolManager()._get_additional_edge_nodes()


@pytest.mark.parametrize("field", ["vless_ws_path", "trojan_ws_path"])
@pytest.mark.parametrize("path", ["relative", "//other.example.com", "/bad\npath"])
def test_happ_rejects_invalid_regional_relay_path(monkeypatch, field, path):
    edges = _fixed_happ_edges()
    edges[0].update({"vless_transport": "ws", field: path})
    _configure_fixed_happ(monkeypatch, edges)
    with pytest.raises(ValueError, match=field):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def test_happ_can_use_ws_for_primary_vless_without_changing_edges(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "vless_primary_transport", "ws")

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    primary = next(
        urlsplit(uri) for uri in uris
        if unquote(urlsplit(uri).fragment) == "🇵🇱 [🛰️]  pl • ws (stable)"
    )
    edge = next(
        urlsplit(uri) for uri in uris
        if unquote(urlsplit(uri).fragment) == "🇷🇺 [⚡]  ru • xhttp (speed)"
    )

    assert parse_qs(primary.query)["type"] == ["ws"]
    assert parse_qs(edge.query)["type"] == ["xhttp"]


@pytest.mark.parametrize("primary_port", [443, 18443])
def test_happ_regional_vless_reality_uses_fleet_self_sni(monkeypatch, tmp_path, primary_port):
    """Региональный VLESS на Reality: TCP к домену узла, SNI — self-SNI флота.

    TCP-хост остаётся доменом узла, но SNI берётся из auto_pick_reality_sni:
    serverNames и ключи у всех узлов флота общие, Trojan живёт на tr-* доменах
    и маршрутизацию не задевает.
    """
    edges = _fixed_happ_edges()
    for edge in edges:
        edge["vless_transport"] = "reality"
    _configure_fixed_happ(monkeypatch, edges)
    monkeypatch.setattr(settings, "vless_primary_transport", "reality")
    monkeypatch.setattr(settings, "vless_primary_reality_port", primary_port)
    monkeypatch.setattr(settings, "auto_pick_reality_target", "ru.example.com:443")
    monkeypatch.setattr(settings, "auto_pick_reality_sni", "ru.example.com")
    monkeypatch.setattr(settings, "auto_pick_reality_private_key", "private-key")
    monkeypatch.setattr(settings, "auto_pick_reality_public_key", "public-key")
    monkeypatch.setattr(settings, "auto_pick_reality_short_id", "7ac7a0ef")
    monkeypatch.setattr(settings, "auto_pick_reality_flow", "xtls-rprx-vision")
    monkeypatch.setattr(settings, "edge_registry_path", tmp_path / "edge-nodes.json")
    monkeypatch.setattr(
        settings,
        "subscription_route_overrides_json",
        json.dumps({
            "DE": {"tcp_relay_host": "relay.example.com", "tcp_relay_port": 18465},
            "FI": {"tcp_relay_host": "relay.example.com", "tcp_relay_port": 18466},
        }),
    )

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    by_fragment = {
        unquote(urlsplit(uri).fragment): urlsplit(uri) for uri in uris
    }
    primary = by_fragment["🇵🇱 [🛰️]  pl • reality (stable)"]
    ru_edge = by_fragment["🇷🇺 [⚡]  ru • reality (speed)"]
    de_edge = by_fragment["🇩🇪 [🛰️]  de • reality (stable)"]
    fi_edge = by_fragment["🇫🇮 [🛰️]  fi • reality (stable)"]

    for part in (primary, ru_edge, de_edge):
        query = parse_qs(part.query)
        assert query["type"] == ["tcp"]
        assert query["security"] == ["reality"]
        assert query["sni"] == ["ru.example.com"]
        assert query["pbk"] == ["public-key"]
        assert query["sid"] == ["7ac7a0ef"]
        assert query["flow"] == ["xtls-rprx-vision"]
        assert query["fp"] == ["firefox"]
    assert primary.hostname == "tr-nl.example.com"
    assert (primary.port, ru_edge.port, de_edge.port, fi_edge.port) == (
        primary_port, 443, 18465, 18466,
    )
    assert ru_edge.hostname == "ru.example.com"
    assert de_edge.hostname == "relay.example.com"
    assert fi_edge.hostname == "relay.example.com"


def test_happ_regional_vless_reality_requires_reality_settings(monkeypatch):
    """Reality на региональной строке без ключей — раскладка падает видимо."""
    edges = _fixed_happ_edges()
    for edge in edges:
        edge["vless_transport"] = "reality"
    _configure_fixed_happ(monkeypatch, edges)
    monkeypatch.setattr(settings, "vless_primary_transport", "reality")
    monkeypatch.setattr(settings, "auto_pick_reality_target", "")
    monkeypatch.setattr(settings, "auto_pick_reality_sni", "")
    monkeypatch.setattr(settings, "auto_pick_reality_private_key", "")
    monkeypatch.setattr(settings, "auto_pick_reality_public_key", "")
    monkeypatch.setattr(settings, "auto_pick_reality_short_id", "")

    with pytest.raises(ValueError, match="fixed Happ layout unavailable"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def test_happ_can_relay_one_region_hysteria_through_another_edge(monkeypatch):
    edges = _fixed_happ_edges()
    edges[0].update({
        "hysteria_front_host": "nl.example.com",
        "hysteria_sni_host": "ru.example.com",
        "hysteria_port_overrides": {"apple_proxy": "9443"},
    })
    _configure_fixed_happ(monkeypatch, edges)

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    ru_hysteria = next(
        uri for uri in uris
        if unquote(urlsplit(uri).fragment) == "🇷🇺 [⚡]  ru • hysteria (speed)"
    )
    parsed = urlsplit(ru_hysteria)
    query = parse_qs(parsed.query)

    assert parsed.hostname == "nl.example.com"
    assert parsed.port == 9443
    assert query["sni"] == ["ru.example.com"]
    assert query["port"] == ["9443"]


def test_happ_can_relay_primary_hysteria_through_an_edge(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "hysteria_primary_front_host", "fi.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_sni_host", "nl.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_port_override", 9443)

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    nl_hysteria = next(
        uri for uri in uris
        if unquote(urlsplit(uri).fragment) == "🇵🇱 [🛰️]  pl • hysteria (stable)"
    )
    parsed = urlsplit(nl_hysteria)
    query = parse_qs(parsed.query)

    assert parsed.hostname == "fi.example.com"
    assert parsed.port == 9443
    assert query["sni"] == ["nl.example.com"]
    assert query["port"] == ["9443"]


def test_happ_rejects_primary_hysteria_direct_cross_region_fallback(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "hysteria_primary_front_host", "fi.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_sni_host", "fi.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_include_cert_pin", False)
    monkeypatch.setattr(settings, "hysteria_primary_include_obfs", False)

    with pytest.raises(ValueError, match="preserves the NL Hysteria TLS identity"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def _happ_profile() -> dict:
    return {
        "protocol": "hysteria2",
        "name": "apple_proxy",
        "port": 8443,
        "config": {"sni": "nl.example.com"},
    }


@pytest.mark.asyncio
async def test_update_profile_uses_only_fixed_allowlisted_queries():
    calls = []

    class FakeDatabase:
        async def execute(self, query, values):
            calls.append((query, values))

    manager = ProtocolManager()
    updated = await manager.update_profile(
        FakeDatabase(),
        17,
        display_name="new name",
        port=8443,
        **{"malicious_column = NULL --": "ignored"},
    )

    assert updated is True
    assert calls[0] == (
        "UPDATE obfuscation_profiles SET display_name = ? WHERE id = ?",
        ("new name", 17),
    )
    assert calls[1] == (
        "UPDATE obfuscation_profiles SET port = ? WHERE id = ?",
        (8443, 17),
    )
    assert calls[2][0] == "UPDATE obfuscation_profiles SET updated_at = ? WHERE id = ?"
    assert len(calls) == 3


def test_amnezia_vpn_key_contains_native_awg_container():
    config = """[Interface]
PrivateKey = test-private-key
Address = 10.8.0.2/32
DNS = 1.1.1.1
MTU = 1420
Jc = 4
Jmin = 40
Jmax = 70
S1 = 0
S2 = 0
H1 = 1
H2 = 2
H3 = 3
H4 = 4

[Peer]
PublicKey = test-public-key
Endpoint = vpn.example.com:51820
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25"""

    payload = _decode_vpn_key(
        ProtocolManager.awg_config_to_vpn_key(
            config, "vpn.example.com", 51820, "deytt./custom"
        )
    )

    assert payload["defaultContainer"] == "amnezia-awg"
    assert payload["description"] == "deytt./custom"
    assert len(payload["containers"]) == 1
    container = payload["containers"][0]
    assert container["container"] == "amnezia-awg"
    assert container["awg"]["isThirdPartyConfig"] is True
    last_config = json.loads(container["awg"]["last_config"])
    assert last_config["client_priv_key"] == "test-private-key"
    assert last_config["server_pub_key"] == "test-public-key"
    assert last_config["hostName"] == "vpn.example.com"


def test_amnezia_vpn_key_can_bundle_distinct_servers():
    config_template = """[Interface]
PrivateKey = client-{host}
Address = 10.8.0.2/32
DNS = 1.1.1.1
MTU = 1420
Jc = 4
Jmin = 40
Jmax = 70
S1 = 17
S2 = 11
H1 = 1
H2 = 2
H3 = 3
H4 = 4

[Peer]
PublicKey = server-key
Endpoint = {host}:51820
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25"""

    payload = _decode_vpn_key(ProtocolManager.awg_configs_to_vpn_key([
        {
            "config": config_template.format(host="nl.example.com"),
            "host": "nl.example.com",
            "port": 51820,
            "name": "Нидерланды",
        },
        {
            "config": config_template.format(host="de.example.com"),
            "host": "de.example.com",
            "port": 51820,
            "name": "Германия",
        },
    ], "deytt./pro"))

    assert payload["defaultContainer"] == "amnezia-awg-nl-example-com"
    assert payload["description"] == "deytt./pro"
    assert len(payload["containers"]) == 2
    hosts = {
        json.loads(container["awg"]["last_config"])["hostName"]
        for container in payload["containers"]
    }
    assert hosts == {"nl.example.com", "de.example.com"}


def test_awg31_validator_requires_new_shared_fields_and_padding():
    import base64

    header_key = base64.b64encode(b"header-protection-key-32-bytes!!").decode()
    config = f"""[Interface]
PrivateKey = client-key
Address = 10.8.3.2/32
S1 = 12
S2 = 16
S3 = 24
S4 = 32
HeaderProtectionKey = {header_key}
RandomTrailers = true
DisableCookies = true

[Peer]
PublicKey = server-key
Endpoint = awg31.example.com:51823
AllowedIPs = 0.0.0.0/0"""

    assert awg31_validation_errors(config) == []
    payload = _decode_vpn_key(
        ProtocolManager.awg_config_to_vpn_key(
            config, "awg31.example.com", 51823, "deytt./pro"
        )
    )
    last_config = json.loads(payload["containers"][0]["awg"]["last_config"])
    assert last_config["HeaderProtectionKey"] == header_key
    assert last_config["RandomTrailers"] == "true"
    assert last_config["DisableCookies"] == "true"
    assert "config S3" in awg31_validation_errors(config.replace("S3 = 24", "S3 = 5"))
    assert "config HeaderProtectionKey" in awg31_validation_errors(
        config.replace(header_key, "not-a-key")
    )


def test_awg15_validator_checks_structure_without_ssh():
    valid_config = """[Interface]
PrivateKey = aaaaaaaa=
Address = 10.8.0.2/32
DNS = 1.1.1.1
Jc = 4
Jmin = 40
Jmax = 70
S1 = 17
S2 = 11

[Peer]
PublicKey = bbbbbbbb=
Endpoint = awg.example.com:51820
AllowedIPs = 0.0.0.0/0"""

    assert awg15_validation_errors(valid_config) == []
    assert "missing PrivateKey" in awg15_validation_errors(valid_config.replace("PrivateKey = aaaaaaaa=", ""))
    assert "missing Address" in awg15_validation_errors(valid_config.replace("Address = 10.8.0.2/32", ""))
    assert "missing PublicKey" in awg15_validation_errors(valid_config.replace("PublicKey = bbbbbbbb=", ""))
    assert "missing Endpoint" in awg15_validation_errors(valid_config.replace("Endpoint = awg.example.com:51820", ""))
    assert awg15_validation_errors("not a valid config") != []

def test_generate_vless_uses_dedicated_endpoint(monkeypatch):
    """VLESS WS можно направить на отдельный сервер, не меняя Hysteria endpoint."""
    namespace = uuid.uuid4()
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(namespace))
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "vless_endpoint_host", "de.example.com")
    monkeypatch.setattr(settings, "vless_transport", "ws")
    monkeypatch.setattr(settings, "vless_ws_path", "/api/v2/vless-events")

    uri = ProtocolManager().generate_vless(
        "🇩🇪 обход #4",
        "active-server.example.com",
        "subscription-token",
    )

    parsed = urlsplit(uri)
    assert parsed.hostname == "de.example.com"
    assert parsed.port == 443
    assert "sni=de.example.com" in parsed.query
    assert "type=ws" in parsed.query
    assert "host=de.example.com" in parsed.query
    assert "alpn=http%2F1.1" in parsed.query
    assert "fp=ios" in parsed.query
    assert "path=%2Fapi%2Fv2%2Fvless-events" in parsed.query
    assert unquote(parsed.fragment) == "🇩🇪 обход #4"


def test_generate_vless_keeps_xhttp_as_rollback(monkeypatch):
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "vless_xhttp_path", "/api/v2/stream-events")

    uri = ProtocolManager().generate_vless(
        "rollback", "nl.example.com", "subscription-token", transport="xhttp",
    )

    query = parse_qs(urlsplit(uri).query)
    assert query["type"] == ["xhttp"]
    assert query["alpn"] == ["h2"]
    assert query["mode"] == ["auto"]


def test_generate_vless_supports_distinct_endpoint_and_sni(monkeypatch):
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))

    uri = ProtocolManager().generate_vless(
        "🇪🇺 автоподбор",
        "active-server.example.com",
        "subscription-token",
        endpoint_host="multi.example.com",
        sni_host="auto.example.com",
    )

    parsed = urlsplit(uri)
    assert parsed.hostname == "multi.example.com"
    assert parse_qs(parsed.query)["sni"] == ["auto.example.com"]


def test_generate_vless_tcp_tls_uses_auto_pick_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "vless_tcp_tls_endpoint_host", "auto.example.com")
    monkeypatch.setattr(settings, "vless_tcp_tls_sni", "auto.example.com")
    monkeypatch.setattr(settings, "vless_tcp_tls_port", 9443)

    uri = ProtocolManager().generate_vless_tcp_tls(
        "🇪🇺 автоподбор", "active-server.example.com", "subscription-token",
    )

    parsed = urlsplit(uri)
    assert parsed.hostname == "auto.example.com"
    assert parsed.port == 9443
    assert "type=tcp" in parsed.query
    assert "security=tls" in parsed.query
    assert "encryption=none" in parsed.query
    assert "sni=auto.example.com" in parsed.query
    assert "fp=firefox" in parsed.query
    assert "flow=xtls-rprx-vision" in parsed.query
    assert "type=xhttp" not in parsed.query


def test_generate_vless_reality_uses_auto_pick_endpoint_and_mask(monkeypatch):
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "vless_tcp_tls_endpoint_host", "auto.example.com")
    monkeypatch.setattr(settings, "auto_pick_public_port", 443)
    monkeypatch.setattr(settings, "auto_pick_reality_sni", "mask.example.com")
    monkeypatch.setattr(settings, "auto_pick_reality_public_key", "P" * 43)
    monkeypatch.setattr(settings, "auto_pick_reality_short_id", "0a1b2c3d")

    uri = ProtocolManager().generate_vless_reality(
        "🇪🇺 автоподбор", "active-server.example.com", "subscription-token",
    )

    parsed = urlsplit(uri)
    query = parse_qs(parsed.query)
    assert parsed.hostname == "auto.example.com"
    assert parsed.port == 443
    # Скорость сырого TCP, но handshake маскируется под реальный сайт:
    # именно из-за отсутствия маскировки сырой TLS режется после handshake.
    assert query["type"] == ["tcp"]
    assert query["security"] == ["reality"]
    assert query["encryption"] == ["none"]
    assert query["sni"] == ["mask.example.com"]
    assert query["pbk"] == ["P" * 43]
    assert query["sid"] == ["0a1b2c3d"]
    assert query["flow"] == ["xtls-rprx-vision"]
    assert query["fp"] == ["firefox"]
    assert unquote(parsed.fragment) == "🇪🇺 автоподбор"


def test_generate_vless_reality_refuses_incomplete_configuration(monkeypatch):
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "auto_pick_reality_public_key", "")

    assert ProtocolManager().generate_vless_reality("🇪🇺 автоподбор", "h", "token") == ""


def test_generate_vless_reality_omits_flow_when_disabled(monkeypatch):
    """Пустой flow публикует Reality без adaptive-фрейминга (строки `flow=` быть не должно)."""
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "auto_pick_reality_public_key", "P" * 43)
    monkeypatch.setattr(settings, "auto_pick_reality_short_id", "0a1b2c3d")
    monkeypatch.setattr(settings, "auto_pick_reality_flow", "")

    uri = ProtocolManager().generate_vless_reality(
        "🇪🇺 автоподбор", "active-server.example.com", "subscription-token",
    )

    query = parse_qs(urlsplit(uri).query)
    assert query["security"] == ["reality"]
    assert "flow" not in query

    monkeypatch.setattr(settings, "auto_pick_reality_flow", "xtls-rprx-vision")
    uri = ProtocolManager().generate_vless_reality(
        "🇪🇺 автоподбор", "active-server.example.com", "subscription-token",
    )
    assert parse_qs(urlsplit(uri).query)["flow"] == ["xtls-rprx-vision"]


def test_fixed_happ_layout_honours_auto_pick_transport(monkeypatch):
    edges = _fixed_happ_edges()
    _configure_fixed_happ(monkeypatch, edges)
    monkeypatch.setattr(settings, "vless_tcp_tls_endpoint_host", "auto.example.com")
    monkeypatch.setattr(settings, "auto_pick_transport", "tcp_tls")
    monkeypatch.setattr(settings, "vless_tcp_tls_sni", "auto.example.com")
    monkeypatch.setattr(settings, "vless_tcp_tls_port", 9443)

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    assert "security=tls" in urlsplit(uris[0]).query
    assert urlsplit(uris[0]).port == 9443

    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    assert "security=reality" in urlsplit(uris[0]).query
    assert urlsplit(uris[0]).port == settings.auto_pick_public_port

    # Обёрнутый транспорт использует то же имя endpoint'а, но путь и ALPN nginx.
    monkeypatch.setattr(settings, "auto_pick_transport", "xhttp")
    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    query = parse_qs(urlsplit(uris[0]).query)
    assert urlsplit(uris[0]).hostname == settings.happ_auto_pick_host
    assert urlsplit(uris[0]).port == 443
    assert query["type"] == ["xhttp"] and query["mode"] == ["auto"]
    assert query["sni"] == ["auto.example.com"]
    assert unquote(urlsplit(uris[0]).fragment) == "🇪🇺 автоподбор • xhttp"

    monkeypatch.setattr(settings, "auto_pick_transport", "ws")
    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    query = parse_qs(urlsplit(uris[0]).query)
    assert query["type"] == ["ws"]
    assert query["alpn"] == ["http/1.1"]
    assert query["sni"] == ["auto.example.com"]
    assert unquote(urlsplit(uris[0]).fragment) == "🇪🇺 автоподбор • ws"


def test_fixed_happ_layout_rejects_unknown_auto_pick_transport(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "auto_pick_transport", "grpc")

    with pytest.raises(ValueError, match="AUTO_PICK_TRANSPORT"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def test_generate_hysteria_uses_primary_nl_obfs_secret(monkeypatch):
    monkeypatch.setattr(settings, "hysteria_obfs_password", "obfs-secret")
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(
        "app.protocols.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="SHA256 Fingerprint=AA:BB"),
    )

    uri, _, _ = ProtocolManager().generate_hysteria(
        "client",
        "nl.example.com",
        {
            "protocol": "hysteria2",
            "port": 8443,
            "config": {"sni": "deytt.space"},
        },
    )

    assert "obfs=salamander" in uri
    assert "obfs-password=obfs-secret" in uri
    assert "sni=deytt.space" in uri


def test_generate_hysteria_uses_configured_cert_pin_without_reading_cert(monkeypatch):
    cert_pin = "ab" * 32
    monkeypatch.setattr(settings, "hysteria_cert_pin_sha256", cert_pin.upper())
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")

    def fail_if_called(*args, **kwargs):
        raise AssertionError("openssl must not run when a certificate pin is configured")

    monkeypatch.setattr("app.protocols.subprocess.run", fail_if_called)

    uri, _, _ = ProtocolManager().generate_hysteria(
        "client",
        "nl.example.com",
        {"protocol": "hysteria2", "port": 8443, "config": {"sni": "nl.example.com"}},
    )

    assert f"pinSHA256={cert_pin}" in uri


def test_happ_uses_direct_nl_hysteria_endpoint(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "vpn_endpoint_host", "proxied.example.com")
    monkeypatch.setattr(settings, "hysteria_endpoint_host", "direct.example.com")

    uris = ProtocolManager().generate_happ_country_uris(
        "client",
        "proxied.example.com",
        [_happ_profile()],
        "subscription-token",
    )

    nl_hysteria = next(
        uri for uri in uris
        if unquote(urlsplit(uri).fragment) == "🇵🇱 [⚡]  pl • hysteria (speed)"
    )
    assert "@direct.example.com:8443?" in nl_hysteria
    assert "sni=nl.example.com" in nl_hysteria


def test_generate_hysteria_keeps_nl_profile_sni_on_primary_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "hysteria_obfs_password", "obfs-secret")
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(
        "app.protocols.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="SHA256 Fingerprint=AA:BB"),
    )

    uri, _, _ = ProtocolManager().generate_hysteria(
        "client",
        "nl.example.com",
        {
            "protocol": "hysteria2",
            "port": 8443,
            "config": {"sni": "deytt.space"},
        },
        endpoint_host="nl.example.com",
    )

    assert "sni=deytt.space" in uri


def test_generate_happ_country_uris_includes_nl_auto_pick(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())

    uris = ProtocolManager().generate_happ_country_uris(
        "client",
        "nl.example.com",
        [_happ_profile()],
        "subscription-token",
    )

    assert [unquote(urlsplit(uri).fragment) for uri in uris] == [
        "🇪🇺 автоподбор • xhttp",
        "🇩🇪 [🛰️]  de • xhttp (stable)",
        "🇩🇪 [🛰️]  de • trojan (stable)",
        "🇩🇪 [⚡]  de • hysteria (speed)",
        "🇫🇮 [🛰️]  fi • xhttp (stable)",
        "🇫🇮 [🛰️]  fi • trojan (stable)",
        "🇫🇮 [⚡]  fi • hysteria (speed)",
        "🇵🇱 [🛰️]  pl • xhttp (stable)",
        "🇵🇱 [🛰️]  pl • trojan (stable)",
        "🇵🇱 [⚡]  pl • hysteria (speed)",
        "🇮🇹 [🛰️]  it • xhttp (stable)",
        "🇮🇹 [🛰️]  it • trojan (stable)",
        "🇮🇹 [⚡]  it • hysteria (speed)",
        "🇷🇺 [⚡]  ru • xhttp (speed)",
        "🇷🇺 [⚡]  ru • trojan (speed)",
        "🇷🇺 [⚡]  ru • hysteria (speed)",
    ]
    auto_pick = urlsplit(uris[0])
    assert auto_pick.hostname == settings.happ_auto_pick_host
    assert auto_pick.port == settings.auto_pick_public_port
    # Happ production default remains XHTTP. Generic Xray accepted WS, while
    # real Happ devices reported dead NL/RU profiles after the switch.
    assert parse_qs(auto_pick.query)["type"] == ["xhttp"]
    assert parse_qs(auto_pick.query)["security"] == ["tls"]
    assert parse_qs(auto_pick.query)["sni"] == [settings.happ_auto_pick_host]
    assert parse_qs(auto_pick.query)["alpn"] == ["h2"]
    assert parse_qs(auto_pick.query)["mode"] == ["auto"]
    assert parse_qs(auto_pick.query)["path"] == [settings.vless_xhttp_path]


def test_generate_happ_country_uris_supports_multiple_edges(monkeypatch):
    _configure_fixed_happ(monkeypatch, [
        {
            "label": "🇩🇪",
            "hysteria_host": "de.example.com",
            "vless_host": "de.example.com",
            "trojan_host": "tr-de.example.com",
        },
        {
            "label": "🇫🇮",
            "hysteria_host": "fi.example.com",
            "vless_host": "fi.example.com",
            "trojan_host": "tr-fi.example.com",
        },
        {
            "label": "🇮🇹",
            "hysteria_host": "it.example.com",
            "vless_host": "it.example.com",
            "trojan_host": "tr-it.example.com",
        },
        {
            "label": "🇷🇺",
            "hysteria_host": "ru.example.com",
            "vless_host": "ru.example.com",
            "trojan_host": "tr-ru.example.com",
            "chain_trojan_host": "tr-chain.example.com",
            "chain_trojan_path": "/ru-de",
        },
    ])

    uris = ProtocolManager().generate_happ_country_uris(
        "client",
        "nl.example.com",
        [_happ_profile()],
        "subscription-token",
    )

    assert len(uris) == 16
    assert [unquote(urlsplit(uri).fragment) for uri in uris] == [
        "🇪🇺 автоподбор • xhttp",
        "🇩🇪 [🛰️]  de • xhttp (stable)", "🇩🇪 [🛰️]  de • trojan (stable)", "🇩🇪 [⚡]  de • hysteria (speed)",
        "🇫🇮 [🛰️]  fi • xhttp (stable)", "🇫🇮 [🛰️]  fi • trojan (stable)", "🇫🇮 [⚡]  fi • hysteria (speed)",
        "🇵🇱 [🛰️]  pl • xhttp (stable)", "🇵🇱 [🛰️]  pl • trojan (stable)", "🇵🇱 [⚡]  pl • hysteria (speed)",
        "🇮🇹 [🛰️]  it • xhttp (stable)", "🇮🇹 [🛰️]  it • trojan (stable)", "🇮🇹 [⚡]  it • hysteria (speed)",
        "🇷🇺 [⚡]  ru • xhttp (speed)", "🇷🇺 [⚡]  ru • trojan (speed)", "🇷🇺 [⚡]  ru • hysteria (speed)",
    ]


def test_published_happ_layout_includes_every_fixed_region_in_order(monkeypatch):
    edges = [
        {
            "label": "🇩🇪",
            "hysteria_host": "de.example.com",
            "vless_host": "de.example.com",
            "trojan_host": "tr-de.example.com",
        },
        {
            "label": "🇮🇹",
            "hysteria_host": "it.example.com",
            "vless_host": "it.example.com",
            "trojan_host": "tr-it.example.com",
        },
        {
            "label": "🇫🇮",
            "hysteria_host": "fi.example.com",
            "vless_host": "fi.example.com",
            "trojan_host": "tr-fi.example.com",
        },
        {
            "label": "🇷🇺",
            "hysteria_host": "ru.example.com",
            "vless_host": "ru.example.com",
            "trojan_host": "tr-ru.example.com",
            "chain_trojan_host": "tr-chain.example.com",
            "chain_trojan_path": "/ru-de",
        },
    ]
    _configure_fixed_happ(monkeypatch, edges)

    uris = ProtocolManager().generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )

    names = [unquote(urlsplit(uri).fragment) for uri in uris]
    assert len(names) == 16
    assert names == [
        "🇪🇺 автоподбор • xhttp",
        "🇩🇪 [🛰️]  de • xhttp (stable)", "🇩🇪 [🛰️]  de • trojan (stable)", "🇩🇪 [⚡]  de • hysteria (speed)",
        "🇫🇮 [🛰️]  fi • xhttp (stable)", "🇫🇮 [🛰️]  fi • trojan (stable)", "🇫🇮 [⚡]  fi • hysteria (speed)",
        "🇵🇱 [🛰️]  pl • xhttp (stable)", "🇵🇱 [🛰️]  pl • trojan (stable)", "🇵🇱 [⚡]  pl • hysteria (speed)",
        "🇮🇹 [🛰️]  it • xhttp (stable)", "🇮🇹 [🛰️]  it • trojan (stable)", "🇮🇹 [⚡]  it • hysteria (speed)",
        "🇷🇺 [⚡]  ru • xhttp (speed)", "🇷🇺 [⚡]  ru • trojan (speed)", "🇷🇺 [⚡]  ru • hysteria (speed)",
    ]


def test_published_happ_layout_fails_when_required_region_is_missing(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges()[:1])

    with pytest.raises(ValueError, match="missing required regions: de, fi, it"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def test_fixed_happ_layout_rejects_partial_edge_without_trojan(monkeypatch):
    _configure_fixed_happ(monkeypatch, [{
        "label": "🇫🇮",
        "hysteria_host": "fi.example.com",
        "vless_host": "fi.example.com",
    }])

    with pytest.raises(ValueError, match="has no Trojan"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


def test_fixed_happ_layout_never_falls_back_on_partial_generation(monkeypatch):
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(
        ProtocolManager,
        "generate_hysteria",
        lambda *args, **kwargs: ("", "", ""),
    )

    with pytest.raises(RuntimeError, match="generated 11 of 16 rows"):
        ProtocolManager().generate_happ_country_uris(
            "client", "nl.example.com", [_happ_profile()], "subscription-token",
        )


class EmptyCursor:
    async def fetchone(self):
        return None


class EmptyDb:
    async def execute(self, *args, **kwargs):
        return EmptyCursor()


class AwgCursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class AwgDb:
    def __init__(self, config):
        self.config = config

    async def execute(self, query, *args, **kwargs):
        if "FROM clients" in query:
            return AwgCursor((self.config, "10.8.0.2"))
        return EmptyCursor()


@pytest.mark.asyncio
@pytest.mark.parametrize("relay", [False, True])
@pytest.mark.parametrize("italy", [False, True])
@pytest.mark.parametrize("tg_id", [None, 123456789, 1000000001, 1000000002, 1000000003])
@pytest.mark.parametrize("tuic_case", ["complete", "uuid_only", "password_only", "disabled"])
async def test_generate_singbox_subscription_adds_protocol_routes(monkeypatch, tmp_path, relay, italy, tg_id, tuic_case):
    server_endpoint = tmp_path / "server_endpoint"
    server_endpoint.write_text("203.0.113.10:443")
    server_pubkey = tmp_path / "server_pubkey"
    server_pubkey.write_text("server-public-key")
    hysteria_cert = tmp_path / "server.crt"
    hysteria_cert.write_text(
        "-----BEGIN CERTIFICATE-----\nTEST-CERTIFICATE\n-----END CERTIFICATE-----\n"
    )

    monkeypatch.setattr(settings, "server_endpoint", server_endpoint)
    monkeypatch.setattr(settings, "server_pubkey", server_pubkey)
    monkeypatch.setattr(settings, "hysteria_cert", hysteria_cert)
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "hysteria_endpoint_host", "nl-hy.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_front_host", "nl-front.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_sni_host", "")
    monkeypatch.setattr(settings, "hysteria_primary_port_override", 9443)
    monkeypatch.setattr(settings, "hysteria_primary_include_obfs", False)
    monkeypatch.setattr(settings, "hysteria_primary_include_cert_pin", True)
    monkeypatch.setattr(settings, "vless_cdn_host", "nl.example.com")
    monkeypatch.setattr(settings, "vless_transport", "ws")
    monkeypatch.setattr(settings, "vless_primary_transport", "ws")
    monkeypatch.setattr(settings, "trojan_endpoint_host", "tr-nl.example.com")
    monkeypatch.setattr(settings, "vless_uuid_namespace", str(uuid.uuid4()))
    monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
    monkeypatch.setattr(settings, "tuic_uuid", "00000000-0000-0000-0000-000000000001" if tuic_case in {"complete", "uuid_only"} else "")
    monkeypatch.setattr(settings, "tuic_password", "test-only-tuic-password" if tuic_case in {"complete", "password_only"} else "")
    monkeypatch.setattr(
        settings,
        "edge_nodes_json",
        json.dumps(
            [
                {
                    "label": "🇩🇪",
                    "hysteria_host": "de.example.com",
                    "vless_host": "de.example.com",
                    "vless_transport": "ws",
                    "trojan_host": "tr-de.example.com",
                },
                {
                    "label": "🇷🇺",
                    "hysteria_host": "ru.example.com",
                    "vless_host": "ru.example.com",
                    "vless_transport": "ws",
                    "trojan_host": "tr-ru.example.com",
                    "chain_trojan_host": "tr-chain.example.com",
                    "chain_trojan_path": "/ru-de",
                },
            ]
        ),
    )
    monkeypatch.setattr(
        "app.protocols.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="SHA256 Fingerprint=AA:BB"),
    )

    profiles = [
        {
            "name": settings.happ_hysteria_profile,
            "protocol": "hysteria2",
            "port": 8443,
            "display_name": "🇳🇱 обход #1",
            "config": {"sni": "nl-cert.example.com"},
        },
    ]

    async def fake_get_profiles(self, db, protocol=None, force_refresh=False):
        return profiles

    monkeypatch.setattr(ProtocolManager, "get_profiles", fake_get_profiles)

    if italy:
        nodes = json.loads(settings.edge_nodes_json)
        nodes.append({
            "label": "🇮🇹",
            "hysteria_host": "it.example.com",
            "vless_host": "it.example.com",
            "vless_transport": "ws",
            "trojan_host": "tr-it.example.com",
        })
        monkeypatch.setattr(settings, "edge_nodes_json", json.dumps(nodes))

    tuic_incomplete = tuic_case in {"uuid_only", "password_only"}
    if tuic_incomplete:
        assert await ProtocolManager().generate_singbox_subscription(
            tg_id, EmptyDb(), password_override="subscription-token",
        ) is None
        return

    config = await ProtocolManager().generate_singbox_subscription(
        tg_id, EmptyDb(), password_override="subscription-token",
    )
    baseline_config = config
    baseline_edge_nodes_json = settings.edge_nodes_json

    if relay:
        nodes = json.loads(settings.edge_nodes_json)
        nodes[0].update({
            "vless_ws_path": "/relay/de-vless",
            "trojan_ws_path": "/relay/de-trojan",
        })
        monkeypatch.setattr(settings, "edge_nodes_json", json.dumps(nodes))
        monkeypatch.setattr(
            settings,
            "subscription_route_overrides_json",
            json.dumps({
                "DE": {
                    "tcp_relay_host": "relay.example.com",
                    "tcp_relay_port": 18465,
                    "hysteria_front_host": "relay.example.com",
                    "hysteria_sni_host": "de.example.com",
                    "hysteria_port_overrides": {
                        settings.happ_hysteria_profile: "18465",
                    },
                    "tuic_front_host": "relay.example.com",
                    "tuic_front_port": 18467,
                },
            }),
        )
        config = await ProtocolManager().generate_singbox_subscription(
            tg_id, EmptyDb(), password_override="subscription-token",
        )

    outbounds = {outbound["tag"]: outbound for outbound in config["outbounds"]}
    tuic_enabled = tuic_case == "complete"
    nl_members = ["route:PL:VLESS", "route:PL:TROJAN", "route:PL:HYSTERIA2"]
    de_members = ["route:DE:VLESS", "route:DE:TROJAN", "route:DE:HYSTERIA2"]
    if tuic_enabled:
        nl_members.append("route:PL:TUIC")
        de_members.append("route:DE:TUIC")
    assert outbounds["route:PL"] == {
        "type": "selector",
        "tag": "route:PL",
        "outbounds": nl_members,
        "default": "route:PL:VLESS",
    }
    assert outbounds["route:DE"] == {
        "type": "selector",
        "tag": "route:DE",
        "outbounds": de_members,
        "default": "route:DE:VLESS",
    }
    assert outbounds["route:PL:VLESS"]["type"] == "vless"
    assert outbounds["route:PL:VLESS"]["transport"]["type"] == "ws"
    assert outbounds["route:PL:TROJAN"]["type"] == "trojan"
    assert outbounds["route:PL:HYSTERIA2"]["server"] == "nl-front.example.com"
    assert outbounds["route:PL:HYSTERIA2"]["server_port"] == 9443
    assert outbounds["route:PL:HYSTERIA2"]["tls"]["server_name"] == "nl-cert.example.com"
    assert outbounds["route:PL:HYSTERIA2"]["tls"]["certificate"].startswith(
        "-----BEGIN CERTIFICATE-----"
    )
    assert outbounds["route:DE:VLESS"]["server"] == (
        "relay.example.com" if relay else "de.example.com"
    )
    assert outbounds["route:DE:VLESS"]["server_port"] == (18465 if relay else 443)
    assert outbounds["route:DE:VLESS"]["tls"]["server_name"] == "de.example.com"
    assert outbounds["route:DE:VLESS"]["transport"]["headers"]["Host"] == "de.example.com"
    assert outbounds["route:DE:VLESS"]["transport"]["path"] == (
        "/relay/de-vless" if relay else settings.vless_ws_path
    )
    assert outbounds["route:DE:TROJAN"]["server"] == (
        "relay.example.com" if relay else "tr-de.example.com"
    )
    assert outbounds["route:DE:TROJAN"]["server_port"] == (18465 if relay else 443)
    assert outbounds["route:DE:TROJAN"]["tls"]["server_name"] == "tr-de.example.com"
    assert outbounds["route:DE:TROJAN"]["transport"]["headers"]["Host"] == "tr-de.example.com"
    assert outbounds["route:DE:TROJAN"]["transport"]["path"] == (
        "/relay/de-trojan" if relay else settings.trojan_ws_path
    )
    assert outbounds["route:DE:HYSTERIA2"]["server"] == (
        "relay.example.com" if relay else "de.example.com"
    )
    assert outbounds["route:DE:HYSTERIA2"]["server_port"] == (18465 if relay else 8443)
    assert outbounds["route:DE:HYSTERIA2"]["tls"]["server_name"] == "de.example.com"
    if relay:
        reality_edges = json.loads(settings.edge_nodes_json)
        reality_edges[0]["vless_transport"] = "reality"
        monkeypatch.setattr(settings, "edge_nodes_json", json.dumps(reality_edges))
        monkeypatch.setattr(settings, "auto_pick_reality_sni", "mask.example.com")
        monkeypatch.setattr(settings, "auto_pick_reality_public_key", "public-key")
        monkeypatch.setattr(settings, "auto_pick_reality_short_id", "7ac7a0ef")
        reality_config = await ProtocolManager().generate_singbox_subscription(
            tg_id, EmptyDb(), password_override="subscription-token",
        )
        reality = next(
            outbound for outbound in reality_config["outbounds"]
            if outbound["tag"] == "route:DE:VLESS"
        )
        assert (reality["server"], reality["server_port"]) == (
            "relay.example.com", 18465,
        )
        # sing-box 1.13.4 emits VLESS+WS fallback for reality edges while xray_routes keeps XHTTP.
        assert reality["tls"]["server_name"] == "de.example.com"
        assert reality["transport"]["type"] == "ws"
        if tg_id is None and not tuic_enabled:
            from app.config import VlessXhttpRoute

            monkeypatch.setattr(settings, "vless_xhttp_routes", {
                "de": VlessXhttpRoute(host="ru.deytt.space", sni="de.deytt.space", port=18465),
            })
            legacy = await ProtocolManager().generate_singbox_subscription(
                tg_id, EmptyDb(), password_override="subscription-token",
            )
            opted_in = await ProtocolManager().generate_singbox_subscription(
                tg_id, EmptyDb(), password_override="subscription-token", xray_routes=True,
            )
            assert "deytt" not in legacy
            assert opted_in["outbounds"] == legacy["outbounds"]
            extension = opted_in["deytt"]["xray_routes"]
            assert extension["version"] == 1
            assert set(extension["routes"]) == {"route:DE:VLESS"}
            route = extension["routes"]["route:DE:VLESS"]
            assert (route["host"], route["port"], route["sni"]) == (
                "ru.deytt.space", 18465, "de.deytt.space",
            )
            assert route["transport"] == "xhttp"
            assert route["uuid"] == reality["uuid"]
    if tuic_enabled:
        expected_tuic = [
            ("route:PL:TUIC", "de.deytt.space", 18476, "pl.deytt.space"),
            ("route:DE:TUIC", "relay.example.com", 18467, "de.deytt.space")
            if relay else ("route:DE:TUIC", "de.deytt.space", 8444, "de.deytt.space"),
            ("route:RU:TUIC", "ru.deytt.space", 8444, "ru.deytt.space"),
        ]
        if italy:
            expected_tuic.append(("route:IT:TUIC", "tr-it.deytt.space", 18464, "it.deytt.space"))
        for tag, server, port, sni in expected_tuic:
            assert outbounds[tag] == {
                "type": "tuic",
                "tag": tag,
                "server": server,
                "server_port": port,
                "uuid": "00000000-0000-0000-0000-000000000001",
                "password": "test-only-tuic-password",
                "congestion_control": "bbr",
                "udp_relay_mode": "native",
                "zero_rtt_handshake": False,
                "heartbeat": "10s",
                "tls": {"enabled": True, "server_name": sni, "alpn": ["h3"]},
                **({"initial_packet_size": 1400, "disable_path_mtu_discovery": True}
                   if tag == "route:PL:TUIC" else {}),
            }
    else:
        assert not any(outbound["type"] == "tuic" for outbound in config["outbounds"])
    assert outbounds["route:RU-DE:CHAIN"]["server"] == "tr-chain.example.com"
    assert outbounds["route:RU-DE:CHAIN"]["transport"]["path"] == "/ru-de"
    assert "sni" not in outbounds["route:DE:HYSTERIA2"]["tls"]
    italy_members = ["route:IT:VLESS", "route:IT:TROJAN", "route:IT:HYSTERIA2"]
    if tuic_enabled:
        italy_members.append("route:IT:TUIC")
    auto_members = [
        "route:DE:VLESS",
        "route:DE:TROJAN",
        "route:DE:HYSTERIA2",
    ]
    if tuic_enabled:
        auto_members.append("route:DE:TUIC")
    auto_members += italy_members if italy else []
    auto_members += [
        "route:PL:VLESS",
        "route:PL:TROJAN",
        "route:PL:HYSTERIA2",
    ]
    if tuic_enabled:
        auto_members.append("route:PL:TUIC")
    assert outbounds["🇪🇺 автоподбор"]["outbounds"] == auto_members
    if italy:
        assert outbounds["route:IT"] == {
            "type": "selector",
            "tag": "route:IT",
            "outbounds": italy_members,
            "default": "route:IT:VLESS",
        }
        assert outbounds["route:IT:VLESS"]["server"] == "it.example.com"
        assert outbounds["route:IT:TROJAN"]["server"] == "tr-it.example.com"
        assert outbounds["route:IT:HYSTERIA2"]["server"] == "it.example.com"
    else:
        assert not any(tag.startswith("route:IT") for tag in outbounds)
    assert config["route"]["final"] == "🇪🇺 автоподбор"

    assert all("sniff" not in inbound for inbound in config["inbounds"])
    tun_inbound = next(inbound for inbound in config["inbounds"] if inbound["type"] == "tun")
    assert tun_inbound["address"] == ["172.19.0.1/30"]
    assert tun_inbound["dns_mode"] == "hijack"
    assert not any(key.startswith("inet") for key in tun_inbound)
    assert config["route"]["rules"][0] == {"action": "sniff"}
    assert config["route"]["rules"][1] == {
        "protocol": "dns",
        "action": "hijack-dns",
    }
    assert all(outbound["type"] != "dns" for outbound in config["outbounds"])

    dns_servers = {server["tag"]: server for server in config["dns"]["servers"]}
    assert dns_servers["remote-dns"]["type"] == "udp"
    assert dns_servers["remote-dns"]["server"] == "1.1.1.1"
    assert dns_servers["local-dns"] == {
        "type": "local",
        "tag": "local-dns",
    }
    assert config["route"]["default_domain_resolver"] == "local-dns"
    assert "block-dns" not in dns_servers
    assert all("address" not in server for server in dns_servers.values())
    assert "independent_cache" not in config["dns"]

    # раздельное туннелирование: RU-перечень идёт direct до финального proxy
    from app.direct_domains import DIRECT_BYPASS_DOMAINS
    direct_rules = [
        rule for rule in config["route"]["rules"]
        if rule.get("outbound") == "direct" and "domain_suffix" in rule
    ]
    assert len(direct_rules) == 1
    assert set(direct_rules[0]["domain_suffix"]) == set(DIRECT_BYPASS_DOMAINS)
    dns_ru = next(
        rule for rule in config["dns"]["rules"]
        if rule.get("action") == "route" and rule.get("server") == "local-dns"
    )
    assert ".xn--p1ai" in dns_ru["domain_suffix"]
    if relay:
        monkeypatch.setattr(settings, "edge_nodes_json", baseline_edge_nodes_json)
        monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
        restored_config = await ProtocolManager().generate_singbox_subscription(
            tg_id, EmptyDb(), password_override="subscription-token",
        )
        assert restored_config == baseline_config


def test_external_probe_tuic_uses_the_same_region_overlay(monkeypatch, tmp_path):
    from app.routers.subscriptions import _external_probe_tuic_uris

    monkeypatch.setattr(settings, "edge_registry_path", tmp_path / "edge-nodes.json")
    monkeypatch.setattr(settings, "tuic_uuid", "00000000-0000-0000-0000-000000000001")
    monkeypatch.setattr(settings, "tuic_password", "test-only-tuic-password")
    monkeypatch.setattr(
        settings,
        "edge_nodes_json",
        json.dumps([
            {
                "label": "🇩🇪", "hysteria_host": "de.example.com",
                "vless_host": "de.example.com", "trojan_host": "tr-de.example.com",
            },
            {
                "label": "🇫🇮", "hysteria_host": "fi.example.com",
                "vless_host": "fi.example.com", "trojan_host": "tr-fi.example.com",
            },
        ]),
    )
    monkeypatch.setattr(
        settings,
        "subscription_route_overrides_json",
        json.dumps({
            "DE": {"tuic_front_host": "relay.example.com", "tuic_front_port": 18467},
        }),
    )

    uris = _external_probe_tuic_uris()
    by_region = {
        unquote(urlsplit(uri).fragment).split(" ", 1)[0]: urlsplit(uri)
        for uri in uris
    }

    de = by_region["🇩🇪"]
    fi = by_region["🇫🇮"]
    assert (de.hostname, de.port) == ("relay.example.com", 18467)
    assert parse_qs(de.query)["sni"] == ["de.deytt.space"]
    assert de.username == "00000000-0000-0000-0000-000000000001"
    assert de.password == "test-only-tuic-password"
    assert (fi.hostname, fi.port) == ("fl.deytt.space", 8444)
    assert parse_qs(fi.query)["sni"] == ["fl.deytt.space"]


@pytest.mark.asyncio
@pytest.mark.parametrize("malformed", [None, "port", "line", "object", "range", "address", "key"])
async def test_generate_singbox_subscription_moves_awg_to_endpoint(monkeypatch, tmp_path, malformed):
    server_endpoint = tmp_path / "server_endpoint"
    server_endpoint.write_text("203.0.113.10:443")
    server_pubkey = tmp_path / "server_pubkey"
    server_pubkey.write_text("server-public-key")
    hysteria_cert = tmp_path / "server.crt"
    hysteria_cert.write_text("cert")

    monkeypatch.setattr(settings, "server_endpoint", server_endpoint)
    monkeypatch.setattr(settings, "server_pubkey", server_pubkey)
    monkeypatch.setattr(settings, "hysteria_cert", hysteria_cert)
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_include_cert_pin", False)
    monkeypatch.setattr(settings, "vless_uuid_namespace", "12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(settings, "edge_nodes_json", "[]")
    monkeypatch.setattr(
        "app.protocols.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="SHA256 Fingerprint=AA:BB"),
    )

    async def fake_get_profiles(self, db, protocol=None, force_refresh=False):
        return [{
            "name": settings.happ_hysteria_profile,
            "protocol": "hysteria2",
            "port": 8443,
            "display_name": "🇳🇱 обход #1",
            "config": {},
        }]

    monkeypatch.setattr(ProtocolManager, "get_profiles", fake_get_profiles)
    awg_config = """[Interface]
PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=

[Peer]
PublicKey = AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE=
Endpoint = wg.example.com:51820
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25
"""

    if malformed == "port":
        awg_config = awg_config.replace(":51820", ":invalid")
    elif malformed == "line":
        awg_config = awg_config.replace("PrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", "PrivateKey")
    elif malformed == "object":
        awg_config = {"invalid": "not an INI string"}
    elif malformed == "range":
        awg_config = awg_config.replace(":51820", ":70000")
    elif malformed == "address":
        awg_config = awg_config.replace("wg.example.com:51820", ":51820")
    elif malformed == "key":
        awg_config = awg_config.replace("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", "bad-key")

    config = await ProtocolManager().generate_singbox_subscription(
        123,
        AwgDb(awg_config),
        password_override="subscription-token",
    )

    assert config is not None
    assert all(outbound["type"] != "wireguard" for outbound in config["outbounds"])
    if malformed:
        assert "endpoints" not in config
        assert any(outbound["type"] == "hysteria2" for outbound in config["outbounds"])
        return
    awg = next(endpoint for endpoint in config["endpoints"] if endpoint["type"] == "wireguard")
    assert awg["system"] is False
    assert awg["address"] == ["10.8.0.2/32"]
    assert awg["private_key"] == "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    assert awg["peers"] == [{
        "address": "wg.example.com",
        "port": 51820,
        "public_key": "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE=",
        "allowed_ips": ["0.0.0.0/0"],
        "persistent_keepalive_interval": 25,
    }]


@pytest.mark.asyncio
async def test_generate_hysteria_subscription_returns_public_happ_url():
    data = await ProtocolManager().generate_hysteria_subscription(
        "client",
        "vpn.example.com",
        EmptyDb(),
    )

    assert data["sub_token"]
    assert data["hysteria_sub_url"].startswith(
        f"https://{settings.happ_subscription_host}/sub/token/",
    )
    assert data["hysteria_sub_url"].endswith("?format=hysteria")


def test_short_region_label_uses_lowercase_country_code():
    manager = ProtocolManager()

    assert manager._short_region_label("🇳🇱") == "🇳🇱 nl"
    assert manager._short_region_label("🇫🇮 Finland") == "🇫🇮 fi"


def test_happ_routing_profile_proxies_ping_and_discord_endpoints():
    from app.routers._shared.happ_metadata import HAPP_PING_URL

    routing_link = ProtocolManager().generate_happ_routing_profile()
    encoded = routing_link.rsplit("/", 1)[-1]
    profile = json.loads(base64.b64decode(encoded))

    assert routing_link.startswith("happ://routing/onadd/")
    assert profile["GlobalProxy"] == "true"
    assert profile["Geoipurl"] == "https://getmy.deytt.space/geo/geoip-ru.dat"
    assert profile["Geositeurl"] == "https://getmy.deytt.space/geo/geosite-ru.dat"
    refreshed = ProtocolManager().generate_happ_routing_profile().rsplit("/", 1)[-1]
    refreshed_profile = json.loads(base64.b64decode(refreshed))
    assert profile["LastUpdated"] == refreshed_profile["LastUpdated"]
    ping_rule = f"full:{urlsplit(HAPP_PING_URL).hostname}"
    assert ping_rule in profile["ProxySites"]
    assert ping_rule not in profile["DirectSites"]
    assert int(profile["LastUpdated"]) > 1795271550
    from app.direct_domains import DIRECT_BYPASS_DOMAINS
    assert profile["DirectSites"][:4] == [
        "geosite:category-ru",
        r"regexp:\.ru$",
        r"regexp:\.xn--p1ai$",
        "domain:deytt.space",
    ]
    assert set(profile["DirectSites"][4:]) == set(DIRECT_BYPASS_DOMAINS)
    # явные non-.ru позиции из пользовательского перечня обязаны быть в профиле
    for domain in ("avito.st", "userapi.com", "yandex.net", "yastatic.net", "vk.com"):
        assert domain in profile["DirectSites"]
    assert profile["DirectIp"] == ["geoip:private", "geoip:ru"]
    assert {
        "discord.com",
        "gateway.discord.gg",
        "cdn.discordapp.com",
        "media.discordapp.net",
        "voice.discord.gg",
    }.issubset(profile["ProxySites"])


def test_traffic_bytes_accepts_direction_suffix():
    """awg show печатает '245.33 MiB received' — суффикс не должен обнулять."""
    from app.protocols_shared import _traffic_bytes
    assert _traffic_bytes("245.33 MiB received") == int(245.33 * 1024 ** 2)
    assert _traffic_bytes("10.13 GiB sent") == int(10.13 * 1024 ** 3)
    assert _traffic_bytes(" 0 B received") == 0
    assert _traffic_bytes("1.5 KB") == 1500
    assert _traffic_bytes("нет данных") == 0


@pytest.mark.asyncio
async def test_get_live_stats_parses_real_awg_show_output():
    """Сквозная проверка: суффиксы received/sent не должны обнулять rx_bytes/tx_bytes."""
    from app._protocols.stats import StatsMixin

    sample = (
        "interface: awg0\n"
        "  public key: AAA=\n"
        "  listening port: 51820\n"
        "peer: OfRaXa1TGDvjGJQADtjVwLlTtp35n8YT4susBk1FXAs=\n"
        "  endpoint: 203.0.113.20:23596\n"
        "  allowed ips: 10.8.0.3/32\n"
        "  latest handshake: 1 minute, 37 seconds ago\n"
        "  transfer: 245.33 MiB received, 10.13 GiB sent\n"
    )

    class _Svc(StatsMixin):
        _stats_cache = {"ts": 0, "data": {}}

        async def _run_cmd(self, *args):
            return sample

    service = _Svc()
    stats = await service.get_live_stats()
    peer = stats["OfRaXa1T"]
    assert peer["rx_bytes"] == int(245.33 * 1024 ** 2)
    assert peer["tx_bytes"] == int(10.13 * 1024 ** 3)
    assert peer["online"] is True
    assert peer["interface"] == "awg0"
    assert stats.source_available is True
    assert json.loads(json.dumps(stats)) == dict(stats)


@pytest.mark.asyncio
async def test_get_live_stats_marks_failed_source_unavailable():
    from app._protocols.stats import StatsMixin

    class _Svc(StatsMixin):
        _stats_cache = {"ts": 0, "data": {}}

        async def _run_cmd(self, *_args):
            raise RuntimeError("service unavailable")

    service = _Svc()
    stats = await service.get_live_stats()
    assert stats == {}
    assert stats.source_available is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method_name", "endpoint"),
    [
        ("get_hysteria_stats", "traffic"),
        ("get_hysteria_online_clients", "online"),
    ],
)
async def test_hysteria_source_requires_each_configured_instance(
    monkeypatch, method_name, endpoint
):
    import aiohttp
    from app._protocols.stats import StatsMixin

    expected_ports = {9999, 10000, 10001, 10002}
    requested_ports = []

    class _Response:
        status = 200

        def __init__(self, payload):
            self.payload = payload

        async def json(self):
            return self.payload

    class _Request:
        def __init__(self, payload=None, fail=False):
            self.payload = payload
            self.fail = fail

        async def __aenter__(self):
            if self.fail:
                raise aiohttp.ClientError("instance unavailable")
            return _Response(self.payload)

        async def __aexit__(self, *_args):
            return False

    class _Session:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        def get(self, url):
            port = int(url.rsplit(":", 1)[1].split("/", 1)[0])
            requested_ports.append(port)
            if port == 10000:
                return _Request(fail=True)
            payload = {"client": {"rx": 100, "tx": 50}} if endpoint == "traffic" else {"client": 1}
            return _Request(payload)

    class _Svc(StatsMixin):
        pass

    monkeypatch.setattr(aiohttp, "ClientSession", _Session)
    service = _Svc()

    result = await getattr(service, method_name)(expected_ports)

    assert result.source_available is False
    assert result.available_ports == expected_ports - {10000}
    if endpoint == "traffic":
        assert result["client"]["rx_bytes"] == 300
        assert result["client"]["tx_bytes"] == 150
    else:
        assert result["client"] == 3


    if endpoint == "traffic":
        start = len(requested_ports)
        narrowed = await service.get_hysteria_stats({9999})
        assert requested_ports[start:] == [9999]
        assert narrowed.source_available is True
        assert result.source_available is False


def test_build_tuic_outbound_all_nodes(monkeypatch):
    from app._protocols.subscriptions.singbox import TUIC_ROUTES, build_tuic_outbound
    from app.routers.subscriptions import _external_probe_tuic_uris

    monkeypatch.setattr(settings, "tuic_uuid", "11111111-2222-3333-4444-555555555555")
    monkeypatch.setattr(settings, "tuic_password", "secret-tuic-pass")

    expected_sni = {
        "PL": "pl.deytt.space",
        "DE": "de.deytt.space",
        "FI": "fl.deytt.space",
        "IT": "it.deytt.space",
        "RU": "ru.deytt.space",
        "US": "us.deytt.space",
        "CA": "ca.deytt.space",
    }
    for region_code, host, port in TUIC_ROUTES:
        outbound = build_tuic_outbound(region_code, tag=f"route:{region_code}:TUIC")
        assert outbound["type"] == "tuic"
        assert outbound["tag"] == f"route:{region_code}:TUIC"
        assert outbound["server"] == host
        assert outbound["server_port"] == port
        assert outbound["uuid"] == "11111111-2222-3333-4444-555555555555"
        assert outbound["password"] == "secret-tuic-pass"
        assert outbound["tls"]["server_name"] == expected_sni[region_code]
        if region_code == "NL":
            assert outbound["initial_packet_size"] == 1400
            assert outbound["disable_path_mtu_discovery"] is True

    uris = _external_probe_tuic_uris()
    assert len(uris) == len(TUIC_ROUTES)
    for uri in uris:
        assert uri.startswith("tuic://")
        assert "secret-tuic-pass" in uri


@pytest.mark.asyncio
async def test_registered_us_edge_uses_direct_quic_and_ru_tcp_relay(monkeypatch, tmp_path):
    from app.edge_registry import write_registry, xray_replicas
    from app.scripts.verify_happ_subscription import validate_subscription

    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "edge_registry_path", tmp_path / "edges.json")
    monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
    write_registry([{
        "label": "\U0001F1FA\U0001F1F8",
        "domain": "us.example.com",
        "trojan_host": "us.example.com",
        "vless_transport": "xhttp",
        "tcp_relay_host": "ru.example.com",
        "tcp_relay_port": 18473,
        "ssh_host": "us.example.com",
        "ssh_key": "/ops/us",
        "xray_mode": "docker",
    }])
    assert xray_replicas()[0]["mode"] == "docker"

    manager = ProtocolManager()
    uris = manager.generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    assert len(uris) == 19
    assert [
        unquote(urlsplit(uri).fragment).split(" • ")[0].split()[-1]
        for uri in uris[1:]
    ] == [country for country in ("de", "fi", "usa", "pl", "it", "ru") for _ in range(3)]
    vless, trojan, hysteria = map(urlsplit, uris[7:10])
    assert validate_subscription("\n".join(uris)) == {"vless": 7, "trojan": 6, "hysteria": 6}
    assert (vless.scheme, trojan.scheme, hysteria.scheme) == ("vless", "trojan", "hy2")
    assert (vless.hostname, vless.port, parse_qs(vless.query)["type"]) == (
        "ru.example.com", 18473, ["xhttp"],
    )
    assert (trojan.hostname, trojan.port) == ("ru.example.com", 18473)
    assert parse_qs(trojan.query)["sni"] == ["us.example.com"]
    assert (hysteria.hostname, hysteria.port) == ("us.example.com", 8443)

    endpoint = tmp_path / "endpoint"
    endpoint.write_text("203.0.113.10:443")
    public_key = tmp_path / "public-key"
    public_key.write_text("test-public-key")
    monkeypatch.setattr(settings, "server_endpoint", endpoint)
    monkeypatch.setattr(settings, "server_pubkey", public_key)
    monkeypatch.setattr(settings, "hysteria_primary_include_cert_pin", False)
    config = await manager.generate_singbox_subscription(
        None, EmptyDb(), password_override="subscription-token",
    )
    outbounds = {outbound["tag"]: outbound for outbound in config["outbounds"]}
    tags = ["route:US:VLESS", "route:US:TROJAN", "route:US:HYSTERIA2"]
    assert outbounds["route:US"]["outbounds"] == tags
    for tag in tags[:2]:
        assert (outbounds[tag]["server"], outbounds[tag]["server_port"]) == (
            "ru.example.com", 18473,
        )
        assert outbounds[tag]["tls"]["server_name"] == "us.example.com"
    assert outbounds[tags[2]]["server"] == "us.example.com"

    write_registry([{
        "label": "\U0001F1EF\U0001F1F5",
        "domain": "jp.example.com",
        "trojan_host": "jp.example.com",
        "vless_transport": "ws",
    }])
    refreshed = await manager.generate_singbox_subscription(
        None, EmptyDb(), password_override="subscription-token",
    )
    refreshed_tags = {outbound["tag"] for outbound in refreshed["outbounds"]}
    assert "route:US" not in refreshed_tags
    assert {"route:JP", "route:JP:VLESS", "route:JP:TROJAN", "route:JP:HYSTERIA2"} <= refreshed_tags


@pytest.mark.asyncio
async def test_us_vless_xhttp_route_settings_include_obfs_and_probe_flag(monkeypatch, tmp_path):
    from app.config import Settings
    from app.routers.subscriptions import _external_probe_tuic_uris

    parsed_settings = Settings(
        vless_xhttp_routes={
            "us": {
                "host": "ru.deytt.space",
                "sni": "us.deytt.space",
                "port": 18473,
                "mode": "auto",
            },
        },
    )
    assert parsed_settings.vless_xhttp_routes["us"].port == 18473

    monkeypatch.setattr(settings, "edge_registry_path", tmp_path / "edges.json")
    (tmp_path / "edges.json").write_text(
        json.dumps([{
            "label": "\U0001F1FA\U0001F1F8",
            "domain": "us.example.com",
            "trojan_host": "us.example.com",
            "vless_transport": "xhttp",
            "tcp_relay_host": "ru.example.com",
            "tcp_relay_port": 18473,
            "include_obfs": True,
            "active": True,
        }]),
        encoding="utf-8",
    )
    _configure_fixed_happ(monkeypatch, _fixed_happ_edges())
    monkeypatch.setattr(settings, "hysteria_obfs_password", "test-salamander")
    monkeypatch.setattr(settings, "hysteria_edge_obfs_enabled", True)
    monkeypatch.setattr(settings, "vless_xhttp_routes", parsed_settings.vless_xhttp_routes)
    monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
    monkeypatch.setattr(settings, "edge_nodes_json", json.dumps(_fixed_happ_edges()))

    endpoint = tmp_path / "endpoint"
    endpoint.write_text("203.0.113.10:443")
    public_key = tmp_path / "public-key"
    public_key.write_text("test-public-key")
    monkeypatch.setattr(settings, "server_endpoint", endpoint)
    monkeypatch.setattr(settings, "server_pubkey", public_key)
    monkeypatch.setattr(settings, "hysteria_primary_include_cert_pin", False)

    manager = ProtocolManager()
    async def fake_profiles(*_args, **_kwargs):
        return [{
            "protocol": "hysteria2",
            "name": settings.happ_hysteria_profile,
            "port": 8443,
            "config": {"obfs": "salamander", "obfs_password": "test-salamander"},
        }]
    monkeypatch.setattr(manager, "get_profiles", fake_profiles)
    config = await manager.generate_singbox_subscription(
        None, EmptyDb(), password_override="subscription-token", xray_routes=True,
    )
    us_xhttp = config["deytt"]["xray_routes"]["routes"]["route:US:VLESS"]
    assert (us_xhttp["host"], us_xhttp["port"], us_xhttp["sni"], us_xhttp["transport"]) == (
        "ru.deytt.space", 18473, "us.deytt.space", "xhttp",
    )
    outbounds = {outbound["tag"]: outbound for outbound in config["outbounds"]}
    assert outbounds["route:US:HYSTERIA2"]["obfs"] == {
        "type": "salamander",
        "password": "test-salamander",
    }

    uris = manager.generate_happ_country_uris(
        "client", "nl.example.com", [_happ_profile()], "subscription-token",
    )
    us_hy = urlsplit(uris[9])
    assert parse_qs(us_hy.query)["obfs"] == ["salamander"]
    assert parse_qs(us_hy.query)["obfs-password"] == ["test-salamander"]

    monkeypatch.setattr(settings, "tuic_uuid", "11111111-1111-4111-8111-111111111111")
    monkeypatch.setattr(settings, "tuic_password", "test-tuic-pass")
    tuic_uris = _external_probe_tuic_uris()
    assert any(unquote(urlsplit(uri).fragment) == "\U0001F1F5\U0001F1F1 pl \u2022 tuic" for uri in tuic_uris)

