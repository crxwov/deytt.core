"""Happ-профиль маршрутизации (base64-кодированный JSON)."""

from app.protocols_shared import *  # noqa: F401,F403

from app.direct_domains import DIRECT_BYPASS_DOMAINS

# Happ compares this Unix timestamp with the previous revision of a named
# routing profile. Keep it stable between subscription requests and bump it
# only when routing semantics change.
HAPP_ROUTING_LAST_UPDATED = "1797619000"
HAPP_PING_HOST = "api.browser.yandex.ru"
HAPP_PING_URL = f"http://{HAPP_PING_HOST}/generate_204"
HAPP_GEOIP_URL = "https://getmy.deytt.space/geo/geoip-ru.dat"
HAPP_GEOSITE_URL = "https://getmy.deytt.space/geo/geosite-ru.dat"


class RoutingProfileMixin:
    def generate_happ_routing_profile(self) -> str:
        """
        Генерирует профиль маршрутизации для Happ/Hiddify.
        Возвращает base64-encoded JSON строку для HTTP-заголовка 'routing'.

        Профиль настраивает:
        - globalProxy=true: весь трафик через VPN
        - Remote DNS через DoH (Cloudflare) — DNS запросы идут через прокси
        - FakeDNS: подмена IP, все запросы через ядро (предотвращает утечки DNS)
        - Telegram и Discord домены в ProxySites
        """
        import base64

        profile = {
            "Name": "deytt-routing",
            "GlobalProxy": "true",
            "RouteOrder": "block-proxy-direct",
            "LastUpdated": HAPP_ROUTING_LAST_UPDATED,
            "RemoteDNSType": "DoH",
            "RemoteDNSDomain": "https://cloudflare-dns.com/dns-query",
            "RemoteDNSIP": "1.1.1.1",
            "DomesticDNSType": "DoH",
            "DomesticDNSDomain": "https://77.88.8.8/dns-query",
            "DomesticDNSIP": "77.88.8.8",
            # Geo rules below must have explicit reachable sources. The public
            # domain serves cached copies so Happ does not depend on GitHub CDN
            # reachability from each user's network.
            "Geoipurl": HAPP_GEOIP_URL,
            "Geositeurl": HAPP_GEOSITE_URL,
            "DnsHosts": {
                "cloudflare-dns.com": "1.1.1.1",
                "common.dot.dns.yandex.net": "77.88.8.8",
            },
            "FakeDNS": "true",
            "DomainStrategy": "IPIfNonMatch",
            "ProxySites": [
                # The availability check must exercise the selected tunnel.
                f"full:{HAPP_PING_HOST}",
                "full:cp.cloudflare.com",
                "full:deytt.space",
                "telegram.org",
                "t.me",
                "tgme.org",
                "telesco.pe",
                "telegra.ph",
                "web.telegram.org",
                "api.telegram.org",
                "discord.com",
                "discord.gg",
                "discordapp.com",
                "discordapp.net",
                "discord.media",
                "discordcdn.com",
                "gateway.discord.gg",
                "cdn.discordapp.com",
                "media.discordapp.net",
                "voice.discord.gg"
            ],
            # Keep domestic traffic and *.deytt.space node/geodata subdomains
            # outside the proxy (exact deytt.space goes via ProxySites above).
            "DirectSites": [
                "geosite:category-ru",
                "regexp:\\.ru$",
                "regexp:\\.xn--p1ai$",
                "domain:deytt.space",
                *DIRECT_BYPASS_DOMAINS,
            ],
            "BlockSites": [],
            "ProxyIp": [],
            "DirectIp": ["geoip:private", "geoip:ru"],
            "BlockIp": []
        }

        profile_json = json.dumps(profile, ensure_ascii=False)
        encoded = base64.b64encode(profile_json.encode("utf-8")).decode("ascii")
        return f"happ://routing/onadd/{encoded}"
