"""Tests for optional direct l3ap/2 route metadata in Connect subscriptions."""

from app.personal_l3ap import add_l3ap_routes


def test_l3ap_routes_skipped_for_non_connect_clients(monkeypatch):
    monkeypatch.setenv("DEYTT_L3AP_FI_ADDR", "fl.deytt.space:18443")
    monkeypatch.setenv("DEYTT_L3AP_FI_PSK", "ab" * 32)
    cfg = {"outbounds": []}
    add_l3ap_routes(cfg, is_connect=False)
    assert "deytt" not in cfg


def test_l3ap_routes_added_for_connect_without_touching_outbounds(monkeypatch):
    monkeypatch.setenv("DEYTT_L3AP_FI_ADDR", "fl.deytt.space:18443")
    monkeypatch.setenv("DEYTT_L3AP_FI_PSK", "AB" * 32)
    monkeypatch.setenv("DEYTT_L3AP_FI_HOP_PORTS", "18450, 18451, invalid, 70000, 18450")
    monkeypatch.setenv("DEYTT_L3AP_DE_ADDR", "de.deytt.space:18443")
    monkeypatch.setenv("DEYTT_L3AP_DE_PSK", "short-invalid")
    cfg = {"outbounds": [{"tag": "route:FI:HYSTERIA2"}]}
    add_l3ap_routes(cfg, is_connect=True)

    assert cfg["outbounds"] == [{"tag": "route:FI:HYSTERIA2"}]
    routes = cfg["deytt"]["l3ap_routes"]
    assert list(routes.keys()) == ["route:FI:L3AP"]
    assert routes["route:FI:L3AP"] == {
        "server_addr": "fl.deytt.space:18443",
        "server_name": "fl.deytt.space",
        "psk_hex": "ab" * 32,
        "tunnel_path": "/api/v1/sync",
        "lane_mode": "auto",
        "frag_enabled": True,
        "hop_ports": [18450, 18451],
    }
    assert "route_hops" not in cfg["deytt"]


def test_l3ap_tuning_merged_global_and_region_and_ignores_invalid(monkeypatch):
    monkeypatch.setenv("DEYTT_L3AP_TUNING_JSON", '{"h2_max_frame_kb": 64, "preferred_profile": "h3-udp"}')
    monkeypatch.setenv("DEYTT_L3AP_FI_ADDR", "fl.deytt.space:18443")
    monkeypatch.setenv("DEYTT_L3AP_FI_PSK", "ab" * 32)
    monkeypatch.setenv("DEYTT_L3AP_FI_TUNING_JSON", '{"h2_max_frame_kb": 32}')
    monkeypatch.setenv("DEYTT_L3AP_DE_ADDR", "de.deytt.space:18443")
    monkeypatch.setenv("DEYTT_L3AP_DE_PSK", "cd" * 32)
    monkeypatch.setenv("DEYTT_L3AP_DE_TUNING_JSON", "not-json")

    cfg = {"outbounds": []}
    add_l3ap_routes(cfg, is_connect=True)

    assert cfg["deytt"]["l3ap_routes"]["route:FI:L3AP"]["tuning"] == {
        "h2_max_frame_kb": 32,
        "preferred_profile": "h3-udp",
    }
    assert cfg["deytt"]["l3ap_routes"]["route:DE:L3AP"]["tuning"] == {
        "h2_max_frame_kb": 64,
        "preferred_profile": "h3-udp",
    }
