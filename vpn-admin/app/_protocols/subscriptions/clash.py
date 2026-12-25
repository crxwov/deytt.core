"""Mihomo / Clash Meta YAML subscription generator for FlClash / FlClashX."""

from typing import Any, Dict, List, Optional
import json
import re
import urllib.parse

import yaml

from app.direct_domains import DIRECT_BYPASS_DOMAINS

CLASH_GROUP_MAIN = "deytt."
CLASH_GROUP_AUTO = "⚡ автоподбор"
CLASH_URL_TEST_URL = "https://www.gstatic.com/generate_204"

_PRIVATE_DIRECT_CIDRS = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "169.254.0.0/16",
)
_RU_NAME_RE = re.compile(r"(?:^|[\s•])ru(?:$|[\s•(])")
_TRUTHY = ("1", "true", "yes")


class ClashSubscriptionMixin:
    @staticmethod
    def _uri_to_clash_proxy(uri: str) -> Optional[Dict[str, Any]]:
        """Convert one vless/trojan/hysteria2 URI into a Mihomo proxy dict."""
        raw = (uri or "").strip()
        if not raw or raw.startswith("#"):
            return None
        try:
            parsed = urllib.parse.urlsplit(raw)
            server = (parsed.hostname or "").strip()
            port = int(parsed.port or 443)
        except ValueError:
            return None
        scheme = (parsed.scheme or "").strip().lower()
        if not server or not 1 <= port <= 65535 or scheme not in ("vless", "trojan", "hy2", "hysteria2"):
            return None

        query_params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        def q(key: str) -> str:
            values = query_params.get(key)
            return values[0].strip() if values else ""

        name = urllib.parse.unquote(parsed.fragment or "").strip() or f"{server}:{port}"
        insecure = q("insecure").lower() in _TRUTHY

        if scheme == "vless":
            uuid = urllib.parse.unquote(parsed.username or "").strip()
            if not uuid:
                return None
            transport = (q("type") or "tcp").lower()
            security = (q("security") or "").lower()
            sni = q("sni") or q("host") or server
            fp = q("fp")
            flow = q("flow")
            alpn = [item.strip() for item in q("alpn").split(",") if item.strip()]

            xhttp_opts: Optional[Dict[str, Any]] = None
            if transport == "xhttp":
                extra_raw = q("extra")
                if extra_raw:
                    try:
                        extra = json.loads(extra_raw)
                    except (TypeError, ValueError):
                        extra = None
                    if isinstance(extra, dict):
                        uplink_method = str(extra.get("uplinkHTTPMethod") or "").strip().upper()
                        uplink_placement = str(extra.get("uplinkDataPlacement") or "").strip().lower()
                        if uplink_method == "GET" or uplink_placement in ("header", "cookie"):
                            # shortcut: skip Xray-only XHTTP GET/header LTE URI; include once Mihomo supports uplink-http-method: GET with header placement
                            return None
                xhttp_opts = {
                    "path": q("path") or "/",
                    "mode": q("mode") or "auto",
                }
                xhttp_host = q("host") or sni
                if xhttp_host:
                    xhttp_opts["host"] = xhttp_host

            proxy: Dict[str, Any] = {
                "name": name,
                "type": "vless",
                "server": server,
                "port": port,
                "uuid": uuid,
                "udp": True,
                "packet-encoding": "xudp",
                "tls": security in ("tls", "reality"),
            }
            if sni:
                proxy["servername"] = sni
            if fp:
                proxy["client-fingerprint"] = fp
            if flow:
                proxy["flow"] = flow
            if alpn:
                proxy["alpn"] = alpn
            if insecure:
                proxy["skip-cert-verify"] = True
            if security == "reality":
                proxy["reality-opts"] = {
                    "public-key": q("pbk"),
                    "short-id": q("sid"),
                }
            if transport == "ws":
                ws_host = q("host") or sni
                ws_opts: Dict[str, Any] = {"path": q("path") or "/"}
                if ws_host:
                    ws_opts["headers"] = {"Host": ws_host}
                proxy["network"] = "ws"
                proxy["ws-opts"] = ws_opts
            elif transport == "xhttp" and xhttp_opts is not None:
                proxy["network"] = "xhttp"
                proxy["xhttp-opts"] = xhttp_opts
            return proxy

        if scheme == "trojan":
            password = urllib.parse.unquote(parsed.username or "").strip()
            if not password:
                return None
            sni = q("sni") or q("host") or server
            fp = q("fp")
            alpn = [item.strip() for item in q("alpn").split(",") if item.strip()]

            proxy = {
                "name": name,
                "type": "trojan",
                "server": server,
                "port": port,
                "password": password,
                "udp": True,
            }
            if sni:
                proxy["sni"] = sni
            if fp:
                proxy["client-fingerprint"] = fp
            if alpn:
                proxy["alpn"] = alpn
            if insecure:
                proxy["skip-cert-verify"] = True
            if (q("type") or "").lower() == "ws":
                ws_host = q("host") or sni
                ws_opts = {"path": q("path") or "/"}
                if ws_host:
                    ws_opts["headers"] = {"Host": ws_host}
                proxy["network"] = "ws"
                proxy["ws-opts"] = ws_opts
            return proxy

        # hy2 / hysteria2
        username = urllib.parse.unquote(parsed.username or "")
        if parsed.password is not None:
            password = f"{username}:{urllib.parse.unquote(parsed.password)}"
        else:
            password = username
        if not password:
            return None

        sni = q("sni") or server
        proxy = {
            "name": name,
            "type": "hysteria2",
            "server": server,
            "port": port,
            "password": password,
        }
        if sni:
            proxy["sni"] = sni

        ports_spec = q("port") or q("mport")
        if ports_spec and ("-" in ports_spec or "," in ports_spec):
            proxy["ports"] = str(ports_spec)
            hop_int = q("mportHopInt")
            if hop_int.isdigit():
                proxy["hop-interval"] = int(hop_int)

        obfs = q("obfs")
        obfs_password = q("obfs-password")
        if obfs and obfs_password:
            proxy["obfs"] = obfs
            proxy["obfs-password"] = obfs_password

        pin = q("pinSHA256") or q("pinsha256")
        if pin:
            # Mihomo pins the exact SHA-256 certificate hash when skip-cert-verify is absent.
            proxy["fingerprint"] = pin
        elif insecure:
            proxy["skip-cert-verify"] = True
        return proxy

    @staticmethod
    def _clash_direct_rules() -> List[str]:
        rules = [f"IP-CIDR,{cidr},DIRECT,no-resolve" for cidr in _PRIVATE_DIRECT_CIDRS]
        rules.extend([
            "DOMAIN-SUFFIX,deytt.space,DIRECT",
            "DOMAIN-SUFFIX,ru,DIRECT",
            "DOMAIN-SUFFIX,su,DIRECT",
            "DOMAIN-SUFFIX,xn--p1ai,DIRECT",
        ])
        for domain in DIRECT_BYPASS_DOMAINS:
            clean = domain.strip().lower()
            if (
                not clean
                or clean in ("ru", "su", "xn--p1ai", "deytt.space")
                or clean.endswith((".ru", ".su", ".xn--p1ai", ".deytt.space"))
            ):
                continue
            rules.append(f"DOMAIN-SUFFIX,{clean},DIRECT")
        return rules

    @staticmethod
    def _clash_dns_config() -> Dict[str, Any]:
        return {
            "enable": True,
            "ipv6": False,
            "respect-rules": True,
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.18.0.1/16",
            "fake-ip-filter": [
                "*.lan",
                "*.local",
                "localhost.ptlogin2.qq.com",
                "+.msftconnecttest.com",
                "+.msftncsi.com",
                "+.deytt.space",
                "+.ru",
                "+.su",
                "+.xn--p1ai",
            ],
            "default-nameserver": ["77.88.8.8", "77.88.8.1"],
            "proxy-server-nameserver": [
                "https://common.dot.dns.yandex.net/dns-query",
                "77.88.8.8",
            ],
            "direct-nameserver": [
                "https://common.dot.dns.yandex.net/dns-query",
                "77.88.8.8",
            ],
            "nameserver": [
                "https://dns.google/dns-query",
                "https://cloudflare-dns.com/dns-query",
            ],
        }

    @staticmethod
    def _is_ru_proxy_name(name: str) -> bool:
        return "🇷🇺" in name or bool(_RU_NAME_RE.search(name.lower()))

    def generate_clash_empty_subscription(self, reason: str = "") -> str:
        """Return a minimal valid Mihomo YAML config without active proxies."""
        label = (reason or "").strip()
        if label:
            proxies = [{"name": label, "type": "socks5", "server": "127.0.0.1", "port": 1}]
            group_proxies = [label, "DIRECT"]
        else:
            proxies = []
            group_proxies = ["DIRECT"]
        config = {
            "mixed-port": 7890,
            "allow-lan": False,
            "mode": "rule",
            "log-level": "warning",
            "ipv6": False,
            "proxies": proxies,
            "proxy-groups": [
                {
                    "name": CLASH_GROUP_MAIN,
                    "type": "select",
                    "proxies": group_proxies,
                }
            ],
            "rules": ["MATCH,DIRECT"],
        }
        return yaml.safe_dump(config, allow_unicode=True, sort_keys=False, width=4096)

    def generate_clash_subscription(self, uris: List[str]) -> str:
        """Build a Russia-optimized Mihomo YAML subscription from Happ/V2Ray URIs."""
        proxies: List[Dict[str, Any]] = []
        used_names: Dict[str, int] = {}
        for uri in uris:
            proxy = self._uri_to_clash_proxy(uri)
            if proxy is None:
                continue
            base_name = proxy["name"]
            if base_name in used_names:
                count = used_names[base_name] + 1
                while f"{base_name} ({count})" in used_names:
                    count += 1
                used_names[base_name] = count
                unique_name = f"{base_name} ({count})"
                used_names[unique_name] = 1
                proxy["name"] = unique_name
            else:
                used_names[base_name] = 1
            proxies.append(proxy)

        if not proxies:
            return ""

        all_names = [proxy["name"] for proxy in proxies]
        auto_names = [name for name in all_names if not self._is_ru_proxy_name(name)] or list(all_names)

        config = {
            "mixed-port": 7890,
            "allow-lan": False,
            "mode": "rule",
            "log-level": "warning",
            "ipv6": False,
            "unified-delay": True,
            "tcp-concurrent": True,
            "dns": self._clash_dns_config(),
            "proxies": proxies,
            "proxy-groups": [
                {
                    "name": CLASH_GROUP_MAIN,
                    "type": "select",
                    "proxies": [CLASH_GROUP_AUTO, *all_names, "DIRECT"],
                },
                {
                    "name": CLASH_GROUP_AUTO,
                    "type": "url-test",
                    "hidden": True,
                    "proxies": auto_names,
                    "url": CLASH_URL_TEST_URL,
                    "interval": 300,
                    "tolerance": 50,
                    "lazy": True,
                },
            ],
            "rules": [
                f"DOMAIN,deytt.space,{CLASH_GROUP_MAIN}",
                *self._clash_direct_rules(),
                f"MATCH,{CLASH_GROUP_MAIN}",
            ],
        }
        return yaml.safe_dump(config, allow_unicode=True, sort_keys=False, width=4096)

