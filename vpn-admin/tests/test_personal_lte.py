import json
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from app import personal_lte


def test_lte_profile_enforces_monthly_limit(monkeypatch):
    monkeypatch.setenv("DEYTT_LTE_OWNER_TG_ID", "456")
    monkeypatch.setattr(personal_lte.settings, "vless_uuid_namespace", "00000000-0000-4000-8000-000000000000")
    base = ["auto", "chain", "other"]
    headers = {"subscription-autoconnect": "1"}
    preamble = ["#subscription-autoconnect: 1"]

    # Below limit: route is included with 🇩🇪 de • lte
    personal_lte.apply_lte_profile(456, "test-token", base, monthly_usage_bytes=0)
    assert len(base) == 4 and base[0] == "auto" and base[2:] == ["chain", "other"]
    uri = urlsplit(base[1])
    query = parse_qs(uri.query)
    assert unquote(uri.fragment) == "🇪🇺 lte • белые списки"
    assert uri.hostname == "front.deytt.space" and uri.port == 443
    assert query["mode"] == ["packet-up"] and query["alpn"] == ["h2,http/1.1"]
    extra = json.loads(query["extra"][0])
    assert extra["uplinkHTTPMethod"] == "GET"
    assert extra["uplinkDataPlacement"] == "header"
    assert extra["scMaxEachPostBytes"] == 4096
    assert headers["subscription-autoconnect"] == "1"
    assert preamble == ["#subscription-autoconnect: 1"]

    # At or above limit (30 GB): route is blocked / excluded
    limit_base = ["auto", "chain", "other"]
    personal_lte.apply_lte_profile(456, "test-token", limit_base, monthly_usage_bytes=30_000_000_000)
    assert limit_base == ["auto", "chain", "other"]

    # Any active user below limit gets the whitelist bypass route
    under_limit = ["auto", "other"]
    personal_lte.apply_lte_profile(789, "test-token", under_limit, monthly_usage_bytes=5_000_000)
    assert len(under_limit) == 3
    assert unquote(urlsplit(under_limit[1]).fragment) == "🇪🇺 lte • белые списки"

    # User at or above limit is excluded
    over_limit = ["auto", "other"]
    personal_lte.apply_lte_profile(789, "test-token", over_limit, monthly_usage_bytes=30_000_000_000)
    assert over_limit == ["auto", "other"]

    # Trial user gets 1 GB limit: allowed below 1 GB, blocked at or above 1 GB
    assert personal_lte.lte_monthly_limit("trial") == 1_000_000_000
    assert personal_lte.lte_monthly_limit("premium") == 30_000_000_000
    assert personal_lte.lte_monthly_limit(None) == 30_000_000_000

    trial_under = ["auto", "other"]
    personal_lte.apply_lte_profile(999, "test-token", trial_under, monthly_usage_bytes=500_000_000, access_type="trial")
    assert len(trial_under) == 3
    assert unquote(urlsplit(trial_under[1]).fragment) == "🇪🇺 lte • белые списки"

    trial_over = ["auto", "other"]
    personal_lte.apply_lte_profile(999, "test-token", trial_over, monthly_usage_bytes=1_000_000_000, access_type="trial")
    assert trial_over == ["auto", "other"]


@pytest.mark.asyncio
async def test_lte_stats_use_separate_de_source(monkeypatch):
    from app._protocols.stats import StatsMixin

    commands = []

    class Probe(StatsMixin):
        async def _run_cmd(self, *args):
            commands.append(args)
            return '{"stat": []}'

    monkeypatch.setattr("app.scripts.sync_xray_clients.get_xray_replicas", lambda: [
        {"host": "de.deytt.space", "user": "probe", "port": 2200},
        {"host": "other.example", "user": "probe", "port": 2200},
    ])
    await Probe().get_xray_stats()
    lte = [cmd for cmd in commands if any("127.0.0.1:10086" in arg for arg in cmd)]
    assert len(lte) == 1 and any("de.deytt.space" in arg for arg in lte[0])
