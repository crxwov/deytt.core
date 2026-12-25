"""Тесты оформления метаданных Happ-подписки."""

import pytest
from app.routers import (
    HAPP_CHANNEL_URL,
    _happ_body_preamble,
    _happ_headers,
    _happ_profile_title,
    _happ_subscription_announcement,
    _happ_userinfo,
)


def test_happ_metadata_describes_unlimited_traffic_and_channel():
    userinfo = _happ_userinfo(1_790_951_622)
    headers = _happ_headers("deytt.", userinfo)
    body = _happ_body_preamble("deytt.", userinfo)

    assert "total=0" in userinfo
    assert headers["Support-Url"] == HAPP_CHANNEL_URL
    assert headers["Profile-Web-Page-Url"] == HAPP_CHANNEL_URL
    assert headers["xray-tun-enable"] == "true"
    assert headers["routing-enable"] == "true"
    assert headers["subscription-autoconnect"] == "1"
    assert headers["subscription-autoconnect-type"] == "lowestdelay"
    assert headers["subscription-ping-onopen-enabled"] == "1"
    assert headers["subscription-auto-update-open-enable"] == "0"
    assert headers["Profile-Update-Interval"] == "1"
    assert headers["no-limit-xhttp-enabled"] == "1"
    assert f"#subscription-userinfo: {userinfo}" in body
    assert f"#support-url: {HAPP_CHANNEL_URL}" in body
    assert "#xray-tun-enable: true" in body
    assert "#subscription-autoconnect: 1" in body
    assert "#subscription-autoconnect-type: lowestdelay" in body
    assert "#subscription-ping-onopen-enabled: 1" in body
    assert "#subscription-auto-update-open-enable: 0" in body
    assert "#profile-update-interval: 1" in body
    assert "#no-limit-xhttp-enabled: 1" in body


def test_happ_ping_measures_through_the_proxy_on_a_reachable_probe_url():
    userinfo = _happ_userinfo(1_790_951_622)
    headers = _happ_headers("deytt.", userinfo)
    body = _happ_body_preamble("deytt.", userinfo)
    check_url = headers["check-url-via-proxy"]

    assert headers["ping-type"] == "proxy"
    assert headers["proxy-ping-mode"] == "default"
    assert "#proxy-ping-mode: default" in body
    assert check_url == "http://api.browser.yandex.ru/generate_204"
    assert "#ping-type: proxy" in body
    assert f"#check-url-via-proxy: {check_url}" in body
    assert headers["server-address-resolve-dns-ip"] == "77.88.8.8"
    assert "yandex" in headers["server-address-resolve-dns-domain"]
    assert "#server-address-resolve-dns-ip: 77.88.8.8" in body


def test_happ_routing_profile_bypasses_all_subdomains_and_uses_yandex_dns():
    import base64
    import json
    from app.protocols import protocols

    routing = protocols.generate_happ_routing_profile()
    assert routing.startswith("happ://routing/onadd/")
    payload = json.loads(base64.b64decode(routing.split("happ://routing/onadd/")[1]).decode("utf-8"))
    assert payload["RouteOrder"] == "block-proxy-direct"
    assert "full:api.browser.yandex.ru" in payload["ProxySites"]
    assert payload["DomesticDNSIP"] == "77.88.8.8"
    assert "domain:deytt.space" in payload["DirectSites"]
    assert "common.dot.dns.yandex.net" in payload["DnsHosts"]


@pytest.mark.asyncio
async def test_happ_device_is_allowed_checks_slots_when_hwid_absent():
    from unittest.mock import AsyncMock
    from starlette.requests import Request
    from app.routers import _happ_device_is_allowed

    class MockCursor:
        def __init__(self, count):
            self._count = count
        async def fetchone(self):
            return (self._count,)

    class MockDB:
        def __init__(self, count):
            self.count = count
        async def execute(self, sql, params=()):
            if "SELECT COUNT(*)" in sql:
                return MockCursor(self.count)
            return MockCursor(0)

    req = Request({"type": "http", "method": "GET", "path": "/sub", "headers": []})

    # When count (4) < limit (5): allowed
    assert await _happ_device_is_allowed(MockDB(4), 12345, req, 5) is True

    # When count (5) >= limit (5): rejected
    assert await _happ_device_is_allowed(MockDB(5), 12345, req, 5) is False


def test_happ_profile_title_contains_username_and_respects_limit():
    title = _happ_profile_title("@very_long_telegram_username")

    assert title.startswith("deytt. • @")
    assert len(title) <= 25


def test_happ_subscription_announcement_lte_quota():
    # Without quota info
    ann = _happ_subscription_announcement("ultra", 4, 10)
    assert ann == "deytt./family • устройства 4/10"

    new_ultra = _happ_subscription_announcement("ultra", 4, 30)
    assert new_ultra == "deytt./ultra • устройства 4/30"

    # With quota info under 30 GB limit
    ann_under = _happ_subscription_announcement("ultra", 4, 10, cdn_usage_bytes=500_000_000)
    assert ann_under == "deytt./family • устройства 4/10\nбелые списки LTE: 0.50/30 ГБ в месяц"
    assert "лимит пока не включён" not in ann_under
    assert "CDN" not in ann_under

    # With quota info at or above limit
    ann_over = _happ_subscription_announcement("ultra", 4, 10, cdn_usage_bytes=30_000_000_000)
    assert ann_over == "deytt./family • устройства 4/10\nбелые списки LTE: 30.00/30 ГБ в месяц · лимит исчерпан"

    unlimited = _happ_subscription_announcement("ultra", 4, None)
    assert unlimited == "deytt./ultra • устройства 4/∞"

    # With trial quota (1 GB limit)
    ann_trial_under = _happ_subscription_announcement("trial", 1, 1, cdn_usage_bytes=300_000_000, cdn_limit_bytes=1_000_000_000)
    assert ann_trial_under == "подписка • устройства 1/1\nбелые списки LTE: 0.30/1 ГБ в месяц"

    ann_trial_over = _happ_subscription_announcement("trial", 1, 1, cdn_usage_bytes=1_000_000_000, cdn_limit_bytes=1_000_000_000)
    assert ann_trial_over == "подписка • устройства 1/1\nбелые списки LTE: 1.00/1 ГБ в месяц · лимит исчерпан"


def test_happ_headers_and_preamble_include_alternative_hwid():
    headers = _happ_headers("deytt.", _happ_userinfo(1_790_951_622))
    body = _happ_body_preamble("deytt.", _happ_userinfo(1_790_951_622))

    assert headers["subscription-alternative-hwid-enabled"] == "true"
    assert "#subscription-alternative-hwid-enabled: true" in body
    assert headers["hide-settings"] == "1"
    assert "#hide-settings: 1" in body
    assert headers["manual-block-user-agent"] == "true"
    assert "#manual-block-user-agent: true" in body


def test_extract_happ_device_headers_supports_desktop_guid_and_alternative_hwid():
    from starlette.requests import Request
    from app.routers import _extract_happ_device_headers

    # Windows GUID with curly braces
    req_guid = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub",
        "headers": [
            (b"x-hwid", b"{aadfbf7d-cab7-4738-9728-584512003b42}"),
            (b"x-device-os", b"Windows"),
            (b"user-agent", b"Happ/4.8.3/Windows/2611171045601"),
        ],
    })
    extracted = _extract_happ_device_headers(req_guid)
    assert extracted is not None
    assert extracted["hwid"] == "aadfbf7d-cab7-4738-9728-584512003b42"
    assert extracted["device_os"] == "Windows"

    # Alternative HWID without hyphens
    req_alt = Request({
        "type": "http",
        "method": "GET",
        "path": "/sub",
        "headers": [
            (b"x-hwid", b"aadfbf7dcab747389728584512003b42"),
        ],
    })
    extracted_alt = _extract_happ_device_headers(req_alt)
    assert extracted_alt is not None
    assert extracted_alt["hwid"] == "aadfbf7dcab747389728584512003b42"

