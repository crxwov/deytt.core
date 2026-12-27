import pytest

from app.personal_anytls import ANYTLS_NODES, add_personal_anytls


@pytest.mark.parametrize("tg_id,is_connect,configured,expected", [
    (42, True, True, True),
    (43, True, True, True),
    (43, False, True, False),
    (42, False, True, False),
    (42, True, False, False),
])
def test_anytls_is_manual_and_available_to_all_connect_accounts(monkeypatch, tg_id, is_connect, configured, expected):
    monkeypatch.setenv("DEYTT_ANYTLS_OWNER_TG_ID", "42")
    for *_, variable in ANYTLS_NODES:
        monkeypatch.delenv(variable, raising=False)
    if configured:
        monkeypatch.setenv("DEYTT_ANYTLS_PASSWORD", "test-only")
    automatic = {"type": "urltest", "outbounds": ["route:DE:HYSTERIA2"]}
    profile = {"outbounds": [automatic]}

    add_personal_anytls(tg_id, profile, is_connect=is_connect)

    assert automatic["outbounds"] == ["route:DE:HYSTERIA2"]
    assert len(profile["outbounds"]) == (2 if expected else 1)
    if expected:
        route = profile["outbounds"][1]
        assert route["tag"] == "route:DE:ANYTLS"
        assert route["type"] == "anytls"
        assert route["password"] == "test-only"
        assert route["idle_session_check_interval"] == "15s"
        assert route["idle_session_timeout"] == "75s"
        assert route["tls"]["enabled"] is True


def test_all_nodes_are_direct_and_use_distinct_credentials(monkeypatch):
    monkeypatch.setenv("DEYTT_ANYTLS_OWNER_TG_ID", "42")
    for region, _, _, _, variable in ANYTLS_NODES:
        monkeypatch.setenv(variable, f"test-{region}")
    profile = {"outbounds": []}

    add_personal_anytls(43, profile, is_connect=True)

    assert [route["tag"] for route in profile["outbounds"]] == [
        f"route:{region}:ANYTLS" for region in ("PL", "DE", "FI", "IT", "US", "CA")
    ]
    for route, (region, host, port, sni, _) in zip(profile["outbounds"], ANYTLS_NODES, strict=True):
        assert "detour" not in route
        assert route["server"] == host
        assert route["server_port"] == port
        assert route["tls"]["server_name"] == sni
        assert route["password"] == f"test-{region}"
