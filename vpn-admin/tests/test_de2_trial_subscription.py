from copy import deepcopy

from app.routers import subscriptions


def test_retired_germany_two_is_absent_from_both_subscription_formats():
    assert subscriptions._TRIAL_USERS == {}
    normal = ["vless://example#de-1", "hy2://example#de-1"]
    connect = {"outbounds": [{"tag": "route:DE:TROJAN"}, {"tag": "route:DE:HYSTERIA2"}]}
    for account_id in (101, 202):
        happ = normal.copy()
        profile = deepcopy(connect)
        subscriptions._inject_trial_de2_happ(account_id, happ)
        subscriptions._inject_trial_de2_singbox(account_id, profile)
        assert happ == normal
        assert profile == connect
