"""Tests for the isolated RU bridge config transformer."""

import importlib.util
from pathlib import Path


MODULE_PATH = Path(__file__).parents[2] / "server-configs/xray/configure_ru_de_bridge.py"
SPEC = importlib.util.spec_from_file_location("configure_ru_de_bridge", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_apply_bridge_config_preserves_telegram_and_replaces_foreign_fallback():
    config = {
        "inbounds": [{"tag": "vless-ru"}],
        "outbounds": [
            {
                "tag": "de-egress",
                "protocol": "vless",
                "settings": {"vnext": [{"address": "old.example", "port": 443, "users": [{"id": "old"}]}]},
                "streamSettings": {"network": "xhttp", "security": "tls"},
            },
            {"tag": "direct", "protocol": "freedom"},
        ],
        "routing": {
            "rules": [
                {"type": "field", "inboundTag": ["vless-ru"], "outboundTag": "telegram-wss-ipv6"},
                {"type": "field", "inboundTag": ["vless-ru"], "outboundTag": "de-egress", "domain": ["domain:youtube.com"]},
                {"type": "field", "inboundTag": ["vless-ru", "trojan-ru"], "outboundTag": "direct", "domain": ["geosite:category-ru"], "ip": ["geoip:ru"]},
                {"type": "field", "inboundTag": ["trojan-ru-de-ws"], "outboundTag": "de-egress"},
            ]
        },
        "unrelated": {"keep": True},
    }

    patched = MODULE.apply_bridge_config(
        config,
        de_egress_host="de.example.com",
        reality_public_key="public-key",
        reality_server_name="ru.example.com",
        reality_short_id="0123456789abcdef",
        service_uuid="service-uuid",
    )

    outbound = next(item for item in patched["outbounds"] if item["tag"] == "de-egress")
    assert outbound["settings"]["vnext"][0]["address"] == "de.example.com"
    assert outbound["settings"]["vnext"][0]["port"] == 443
    assert outbound["settings"]["vnext"][0]["users"][0]["id"] == "service-uuid"
    assert outbound["streamSettings"]["security"] == "tls"
    assert outbound["streamSettings"]["tlsSettings"]["serverName"] == "de.example.com"
    assert outbound["streamSettings"]["xhttpSettings"]["mode"] == "auto"

    rules = patched["routing"]["rules"]
    assert rules[0]["outboundTag"] == "telegram-wss-ipv6"
    assert any(rule.get("inboundTag") == ["trojan-ru-de-ws"] for rule in rules)

    v4_out = next(item for item in patched["outbounds"] if item["tag"] == "youtube-direct-ru-v4")
    v6_out = next(item for item in patched["outbounds"] if item["tag"] == "youtube-direct-ru-v6")
    assert v4_out["protocol"] == "freedom"
    assert v4_out["streamSettings"]["sockopt"]["domainStrategy"] == "UseIPv4"
    assert v6_out["protocol"] == "freedom"
    assert v6_out["streamSettings"]["sockopt"]["domainStrategy"] == "UseIPv6"

    yt_v6_idx = next(i for i, r in enumerate(rules) if r.get("ruleTag") == "ru-youtube-media-direct-v6")
    yt_v4_idx = next(i for i, r in enumerate(rules) if r.get("ruleTag") == "ru-youtube-direct-v4")
    restricted_idx = next(i for i, r in enumerate(rules) if r.get("ruleTag") == "ru-restricted-de-egress")
    assert yt_v6_idx < yt_v4_idx < restricted_idx
    assert rules[restricted_idx]["inboundTag"] == ["ru-restricted-socks"]
    assert rules[restricted_idx]["outboundTag"] == "de-egress"
    assert not any(
        r.get("outboundTag") == "de-egress"
        and set(r.get("inboundTag", [])) & {"vless-ru", "trojan-ru", "vless-ws"}
        for r in rules
    )
    assert not any("geoip:ru" in r.get("ip", []) for r in rules)

    yt_v4_domains = set(rules[yt_v4_idx]["domain"])
    assert "domain:youtube.com" in yt_v4_domains
    assert "full:youtubei.googleapis.com" in yt_v4_domains
    assert "domain:google.com" not in yt_v4_domains
    assert "domain:googleapis.com" not in yt_v4_domains
    assert "trojan-ru-de-ws" not in rules[yt_v4_idx]["inboundTag"]
    assert "trojan-ru-de-ws" not in rules[yt_v6_idx]["inboundTag"]
    assert patched["unrelated"] == {"keep": True}


def test_apply_bridge_config_keeps_reality_as_explicit_rollback_transport():
    config = {
        "outbounds": [{
            "tag": "de-egress",
            "settings": {"vnext": [{"users": [{}]}]},
        }],
    }

    patched = MODULE.apply_bridge_config(
        config,
        de_egress_host="de.example.com",
        reality_public_key="public-key",
        reality_server_name="ru.example.com",
        reality_short_id="0123456789abcdef",
        service_uuid="service-uuid",
        transport="reality",
    )

    outbound = patched["outbounds"][0]
    assert outbound["settings"]["vnext"][0]["port"] == 8443
    assert outbound["streamSettings"]["security"] == "reality"
    assert outbound["streamSettings"]["xhttpSettings"]["mode"] == "packet-up"
