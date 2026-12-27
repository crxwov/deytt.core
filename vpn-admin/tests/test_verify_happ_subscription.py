from collections import Counter
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

import pytest

from app.config import VlessXhttpRoute, settings
from app.protocols import ProtocolManager
from app.scripts.verify_happ_subscription import validate_subscription


def _profile():
    return {
        "protocol": "hysteria2",
        "name": "apple_proxy",
        "port": 8443,
        "config": {"sni": "nl.example.com"},
    }


def test_validator_covers_fixed_layout(monkeypatch):
    monkeypatch.setattr(settings, "happ_hysteria_profile", "apple_proxy")
    monkeypatch.setattr(settings, "happ_auto_pick_host", "auto.example.com")
    monkeypatch.setattr(settings, "trojan_endpoint_host", "tr-nl.example.com")
    monkeypatch.setattr(settings, "vless_uuid_namespace", "12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(settings, "hysteria_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "vpn_endpoint_host", "nl.example.com")
    monkeypatch.setattr(settings, "vless_cdn_host", "nl.example.com")
    monkeypatch.setattr(settings, "hysteria_obfs_password", "")
    monkeypatch.setattr(settings, "hysteria_edge_obfs_enabled", False)
    monkeypatch.setattr(
        settings,
        "edge_nodes_json",
        '[{"label":"🇷🇺","hysteria_host":"ru.example.com",'
        '"vless_host":"ru.example.com","trojan_host":"tr-ru.example.com",'
        '"vless_front_host":"tr-ru.example.com","vless_transport":"ws",'
        '"chain_trojan_host":"tr-chain.example.com",'
        '"chain_trojan_path":"/ru-de"},'
        '{"label":"🇩🇪","hysteria_host":"de.example.com",'
        '"vless_host":"de.example.com","trojan_host":"tr-de.example.com"},'
        '{"label":"🇫🇮","hysteria_host":"fi.example.com",'
        '"vless_host":"fi.example.com","trojan_host":"tr-fi.example.com"},'
        '{"label":"🇮🇹","hysteria_host":"it.example.com",'
        '"vless_host":"it.example.com","trojan_host":"tr-it.example.com"}]',
    )
    monkeypatch.setattr(
        "app.protocols.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="SHA256 Fingerprint=AA:BB"),
    )
    manager = ProtocolManager()
    text = "\n".join(manager.generate_happ_country_uris(
        "client", "nl.example.com", [_profile()], "subscription-token",
    ))

    assert validate_subscription(text) == Counter({
        "vless": 6,
        "trojan": 5,
        "hysteria": 5,
    })
    profile_names = {unquote(urlsplit(uri).fragment) for uri in text.splitlines()}
    assert any(name.startswith("🇮🇹 [🛰️]  it •") for name in profile_names)
    assert "🇮🇹 [🛰️]  it • trojan (stable)" in profile_names
    assert "🇮🇹 [⚡]  it • hysteria (speed)" in profile_names
    assert "🇷🇺 [⚡]  ru • trojan (speed)" in profile_names
    assert "🇷🇺 [⚡]  ru • hysteria (speed)" in profile_names


def test_validator_rejects_incompatible_xhttp_mode(monkeypatch):
    monkeypatch.setattr(settings, "edge_nodes_json", "")

    with pytest.raises(ValueError, match="invalid mode"):
        validate_subscription(
            "vless://id@nl.example.com:443?type=xhttp&security=tls&alpn=h2"
            "&sni=nl.example.com&path=/x&mode=stream-one\n"
            "vless://id@nl.example.com:443?type=xhttp&security=tls&alpn=h2"
            "&sni=nl.example.com&path=/x&mode=stream-one\n"
            "hy2://token@nl.example.com:8443?sni=nl.example.com",
        )


def test_validator_accepts_vless_websocket(monkeypatch):
    monkeypatch.setattr(settings, "edge_nodes_json", "")
    monkeypatch.setattr(settings, "auto_pick_transport", "ws")
    monkeypatch.setattr(settings, "vless_transport", "ws")
    text = (
        "vless://id@auto.example.com:443?type=ws&security=tls&alpn=http%2F1.1"
        "&sni=auto.example.com&host=auto.example.com&path=/vless#🇪🇺 автоподбор • ws\n"
        "vless://id@nl.example.com:443?type=ws&security=tls&alpn=http%2F1.1"
        "&sni=nl.example.com&host=nl.example.com&path=/vless#🇵🇱 [🛰️]  pl • ws (stable)\n"
        "trojan://pw@tr-nl.example.com:443?type=ws&security=tls&alpn=http%2F1.1"
        "&sni=tr-nl.example.com&host=tr-nl.example.com&path=/x#🇵🇱 [🛰️]  pl • trojan (stable)\n"
        "hy2://token@nl.example.com:8443?sni=nl.example.com#🇵🇱 [⚡]  pl • hysteria (speed)"
    )

    assert validate_subscription(text)["vless"] == 2


def test_validator_accepts_tcp_tls_auto_pick(monkeypatch):
    monkeypatch.setattr(settings, "edge_nodes_json", "")
    monkeypatch.setattr(settings, "auto_pick_transport", "tcp_tls")
    monkeypatch.setattr(settings, "vless_transport", "xhttp")
    text = (
        "vless://id@auto.example.com:9443?type=tcp&security=tls&encryption=none"
        "&sni=auto.example.com&fp=chrome#🇪🇺 автоподбор • tcp-tls\n"
        "vless://id@nl.example.com:443?type=xhttp&security=tls&alpn=h2"
        "&sni=nl.example.com&path=/x&mode=auto#🇵🇱 [🛰️]  pl • xhttp (stable)\n"
        "trojan://pw@tr-nl.example.com:443?type=ws&security=tls&alpn=http%2F1.1"
        "&sni=tr-nl.example.com&host=tr-nl.example.com&path=/x#🇵🇱 [🛰️]  pl • trojan (stable)\n"
        "hy2://token@nl.example.com:8443?sni=nl.example.com#🇵🇱 [⚡]  pl • hysteria (speed)"
    )

    assert validate_subscription(text)["vless"] == 2


def _tail_rows() -> str:
    return (
        "vless://id@nl.example.com:443?type=xhttp&security=tls&alpn=h2"
        "&sni=nl.example.com&path=/x&mode=auto#🇵🇱 [🛰️]  pl • xhttp (stable)\n"
        "trojan://pw@tr-nl.example.com:443?type=ws&security=tls&alpn=http%2F1.1"
        "&sni=tr-nl.example.com&host=tr-nl.example.com&path=/x#🇵🇱 [🛰️]  pl • trojan (stable)\n"
        "hy2://token@nl.example.com:8443?sni=nl.example.com#🇵🇱 [⚡]  pl • hysteria (speed)"
    )


def test_validator_accepts_reality_auto_pick(monkeypatch):
    monkeypatch.setattr(settings, "edge_nodes_json", "")
    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    monkeypatch.setattr(settings, "vless_transport", "xhttp")
    text = (
        "vless://id@auto.example.com:443?type=tcp&security=reality&encryption=none"
        "&pbk=PUBLICKEY&sni=mask.example.com&fp=chrome&sid=0a1b2c3d"
        "&flow=xtls-rprx-vision#🇪🇺 автоподбор • reality\n" + _tail_rows()
    )

    assert validate_subscription(text)["vless"] == 2


def test_validator_accepts_flowless_reality_when_disabled(monkeypatch):
    """Проверка следует за настройкой, иначе тестовый разворот транспорта не пройти."""
    monkeypatch.setattr(settings, "edge_nodes_json", "")
    monkeypatch.setattr(settings, "auto_pick_reality_flow", "")
    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    monkeypatch.setattr(settings, "vless_transport", "xhttp")
    row = (
        "vless://id@auto.example.com:443?type=tcp&security=reality&encryption=none"
        "&pbk=PUBLICKEY&sni=mask.example.com&fp=chrome&sid=0a1b2c3d#🇪🇺 автоподбор • reality"
    )

    assert validate_subscription(row + "\n" + _tail_rows())["vless"] == 2

    with pytest.raises(ValueError, match="unexpected flow"):
        validate_subscription(
            row.replace("#🇪🇺", "&flow=xtls-rprx-vision#🇪🇺") + "\n" + _tail_rows()
        )


@pytest.mark.parametrize("broken_row", [
    # Без pbk клиент подключается, но трафик не идёт.
    "vless://id@auto.example.com:443?type=tcp&security=reality&encryption=none"
    "&sni=mask.example.com&fp=chrome&sid=0a1b2c3d&flow=xtls-rprx-vision#🇪🇺 автоподбор • reality",
    # Reality без vision-flow теряет заявленный профиль маскировки.
    "vless://id@auto.example.com:443?type=tcp&security=reality&encryption=none"
    "&pbk=PUBLICKEY&sni=mask.example.com&fp=chrome&sid=0a1b2c3d#🇪🇺 автоподбор • reality",
])
def test_validator_rejects_incomplete_reality_auto_pick(monkeypatch, broken_row):
    monkeypatch.setattr(settings, "edge_nodes_json", "")
    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    monkeypatch.setattr(settings, "vless_transport", "xhttp")

    with pytest.raises(ValueError, match="vless:"):
        validate_subscription(broken_row + "\n" + _tail_rows())


def test_validator_accepts_prod_cascaded_hysteria_and_xhttp_routes(monkeypatch):
    monkeypatch.setattr(settings, "happ_hysteria_profile", "apple_proxy")
    monkeypatch.setattr(settings, "happ_auto_pick_host", "multi.example.com")
    monkeypatch.setattr(settings, "trojan_endpoint_host", "tr-pl.example.com")
    monkeypatch.setattr(settings, "vless_uuid_namespace", "12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(settings, "hysteria_endpoint_host", "pl.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_front_host", "de.example.com")
    monkeypatch.setattr(settings, "hysteria_primary_sni_host", "pl.example.com")
    monkeypatch.setattr(settings, "vpn_endpoint_host", "pl.example.com")
    monkeypatch.setattr(settings, "vless_cdn_host", "pl.example.com")
    monkeypatch.setattr(settings, "hysteria_obfs_password", "")
    monkeypatch.setattr(settings, "hysteria_edge_obfs_enabled", False)
    monkeypatch.setattr(settings, "subscription_route_overrides_json", "")
    monkeypatch.setattr(settings, "vless_xhttp_routes", {
        "auto": VlessXhttpRoute(host="multi.deytt.space", sni="multi.deytt.space"),
        "de": VlessXhttpRoute(host="de-ingress.deytt.space", sni="de-ingress.deytt.space"),
        "fi": VlessXhttpRoute(host="fi-ingress.deytt.space", sni="fi-ingress.deytt.space"),
        "pl": VlessXhttpRoute(host="ru.deytt.space", sni="ru.deytt.space"),
        "ru": VlessXhttpRoute(host="ru.deytt.space", sni="ru.deytt.space"),
    })
    monkeypatch.setattr(
        settings,
        "edge_nodes_json",
        '[{"label":"🇷🇺","hysteria_host":"ru.example.com",'
        '"vless_host":"ru.example.com","trojan_host":"tr-ru.example.com"},'
        '{"label":"🇩🇪","hysteria_host":"de.example.com",'
        '"vless_host":"de.example.com","trojan_host":"tr-de.example.com"},'
        '{"label":"🇫🇮","hysteria_host":"fi.example.com",'
        '"vless_host":"fi.example.com","trojan_host":"tr-fi.example.com"},'
        '{"label":"🇮🇹","hysteria_host":"it.example.com",'
        '"hysteria_front_host":"tr-it.example.com","hysteria_sni_host":"it.example.com",'
        '"vless_host":"it.example.com","trojan_host":"tr-it.example.com","vless_transport":"ws"},'
        '{"label":"🇨🇦","hysteria_host":"ca.deytt.space",'
        '"vless_host":"ca.example.com","trojan_host":"ru.example.com","vless_transport":"xhttp"}]',
    )
    monkeypatch.setattr(
        "app.protocols.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="SHA256 Fingerprint=AA:BB"),
    )
    manager = ProtocolManager()
    text = "\n".join(manager.generate_happ_country_uris(
        "client", "pl.example.com", [_profile()], "subscription-token",
    ))

    assert validate_subscription(text) == Counter({
        "vless": 7,
        "trojan": 6,
        "hysteria": 6,
    })
    profile_names = {unquote(urlsplit(uri).fragment) for uri in text.splitlines()}
    assert "🇨🇦 [🛰️]  ca • hysteria (stable)" in profile_names
    assert "🇵🇱 [🛰️]  pl • hysteria (stable)" in profile_names
    assert "🇮🇹 [🛰️]  it • hysteria (stable)" in profile_names
    assert "🇩🇪 [⚡]  de • hysteria (speed)" in profile_names
    assert "🇫🇮 [⚡]  fi • hysteria (speed)" in profile_names
    assert "🇷🇺 [⚡]  ru • hysteria (speed)" in profile_names

    from urllib.parse import quote
    broken = text.replace(
        quote("🇨🇦 [🛰️]  ca • hysteria (stable)"),
        quote("🇨🇦 [⚡]  ca • hysteria (speed)"),
    )
    assert broken != text
    with pytest.raises(ValueError, match="profile order"):
        validate_subscription(broken)
