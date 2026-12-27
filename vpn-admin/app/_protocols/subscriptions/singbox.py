"""Sing-box подписка: полный конфиг (inbounds/outbounds/dns/route) для Happ/Hiddify."""

import base64
import os
import binascii
import ipaddress
from app.awg_config import AWG_RELAY_PORTS

from app.protocols_shared import (
    Any,
    Dict,
    List,
    Optional,
    VLESS_TLS_FINGERPRINT,
    asyncio,
    base64,
    json,
    logger,
    os,
    settings,
    uuid,
)

from app.direct_domains import DIRECT_BYPASS_DOMAINS

SINGBOX_GEOSITE_URL = "https://getmy.deytt.space/geo/geosite-ru.srs"
SINGBOX_GEOIP_URL = "https://getmy.deytt.space/geo/geoip-ru.srs"

_SPB_RELAY_HOSTS = frozenset({
    "ru.deytt.space",
    "tr-ru.deytt.space",
    "tr-pl.deytt.space",
    "tr-de.deytt.space",
    "tr-fi.deytt.space",
    "tr-it.deytt.space",
    "tr-us.deytt.space",
    "tr-ca.deytt.space",
    "tr-nl.deytt.space",
    "de-ingress.deytt.space",
    "fi-ingress.deytt.space",
    "multi.deytt.space",
})


def _infer_route_hops(tag: str, entry: dict) -> list[str]:
    if not isinstance(tag, str) or not tag.startswith("route:") or not isinstance(entry, dict):
        return []
    parts = tag.split(":")
    if len(parts) < 2:
        return []
    dest = parts[1].strip().lower()
    if not dest:
        return []
    host = str(entry.get("server") or entry.get("address") or entry.get("host") or "").strip().lower()
    if not host:
        return []
    tls_obj = entry.get("tls")
    sni = str(
        (tls_obj.get("server_name") if isinstance(tls_obj, dict) else None)
        or entry.get("sni")
        or ""
    ).strip().lower()
    proto = str(entry.get("type") or entry.get("protocol") or "").strip().lower()

    if host in _SPB_RELAY_HOSTS:
        if dest in ("us", "ca") and (sni in ("tr-us.deytt.space", "tr-ca.deytt.space") or proto == "anytls"):
            return ["spb", "de"]
        if dest != "ru":
            return ["spb"]
        return []
    if host == "fl.deytt.space" and dest != "fi":
        return ["fi"]
    if host in ("de.deytt.space", "auto.deytt.space") and dest != "de":
        return ["de"]
    if host == "front.deytt.space":
        return ["moscow"]
    return []


def attach_route_hops(singbox_config: dict) -> dict:
    """Populate `deytt.route_hops` from outbound/endpoint/xray_routes relay hosts."""
    if not isinstance(singbox_config, dict):
        return singbox_config
    hops: dict[str, list[str]] = {}

    def _record(tag, entry) -> None:
        if not isinstance(tag, str) or not isinstance(entry, dict):
            return
        inferred = _infer_route_hops(tag, entry)
        if inferred:
            hops[tag] = inferred

    for item in singbox_config.get("outbounds") or ():
        if isinstance(item, dict):
            _record(item.get("tag"), item)
    for item in singbox_config.get("endpoints") or ():
        if isinstance(item, dict):
            _record(item.get("tag"), item)
    deytt_ext = singbox_config.get("deytt")
    if isinstance(deytt_ext, dict):
        xray_routes = deytt_ext.get("xray_routes")
        if isinstance(xray_routes, dict) and isinstance(xray_routes.get("routes"), dict):
            for tag, entry in xray_routes["routes"].items():
                _record(tag, entry)

    if hops:
        if not isinstance(deytt_ext, dict):
            deytt_ext = {}
            singbox_config["deytt"] = deytt_ext
        deytt_ext["route_hops"] = hops
    return singbox_config

TUIC_ROUTES = (
    ("PL", "de.deytt.space", 18476),
    ("DE", "de.deytt.space", 8444),
    ("FI", "fl.deytt.space", 8444),
    ("IT", "tr-it.deytt.space", 18464),
    ("RU", "ru.deytt.space", 8444),
    # disabled 2026-12-22 (US outage): ("US", "us.deytt.space", 8444),
    ("CA", "ca.deytt.space", 8444),
)

TUIC_SNIS = {
    "PL": "pl.deytt.space",
    "DE": "de.deytt.space",
    "FI": "fl.deytt.space",
    "IT": "it.deytt.space",
    "RU": "ru.deytt.space",
    "US": "us.deytt.space",
    "CA": "ca.deytt.space",
}


def build_tuic_outbound(
    region_code: str, *, tag: str = "external-probe",
    region: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tuic_uuid = settings.tuic_uuid.strip()
    tuic_password = settings.tuic_password
    if bool(tuic_uuid) != bool(tuic_password):
        raise ValueError("TUIC credentials are incomplete")
    if not tuic_uuid or not tuic_password:
        raise ValueError("TUIC credentials are not configured")
    endpoint = next(
        (route for route in TUIC_ROUTES if route[0] == region_code.upper()), None
    )
    if endpoint is None:
        raise ValueError("unknown TUIC route")
    region_code, default_server, default_port = endpoint
    region = region or {}
    server = str(region.get("tuic_front_host") or default_server).strip()
    try:
        server_port = int(region.get("tuic_front_port") or default_port)
    except (TypeError, ValueError):
        raise ValueError("invalid TUIC relay port") from None
    if not server or not 1 <= server_port <= 65535:
        raise ValueError("invalid TUIC relay endpoint")
    outbound: dict[str, Any] = {
        "type": "tuic",
        "tag": tag,
        "server": server,
        "server_port": server_port,
        "uuid": tuic_uuid,
        "password": tuic_password,
        "congestion_control": "bbr",
        "udp_relay_mode": "native",
        "zero_rtt_handshake": False,
        "heartbeat": "10s",
        "tls": {
            "enabled": True,
            "server_name": TUIC_SNIS.get(region_code.upper(), f"{region_code.lower()}.deytt.space"),
            "alpn": ["h3"],
        },
    }
    if region_code in ("NL", "PL"):
        outbound["initial_packet_size"] = 1400
        outbound["disable_path_mtu_discovery"] = True
    return outbound


class SingboxSubscriptionMixin:
    @staticmethod
    def _build_vless_ws_outbound(
        tag: str, server: str, sni: str, client_uuid: str, *,
        server_port: int = 443, ws_path: str = "",
    ) -> Dict[str, Any]:
        return {
            "type": "vless",
            "tag": tag,
            "server": server,
            "server_port": server_port,
            "uuid": client_uuid,
            "packet_encoding": "xudp",
            "tls": {
                "enabled": True,
                "server_name": sni,
                "alpn": ["http/1.1"],
                "utls": {"enabled": True, "fingerprint": "firefox"},
            },
            "transport": {
                "type": "ws",
                "path": ws_path or settings.vless_ws_path,
                "headers": {"Host": sni},
            },
        }

    @staticmethod
    def _build_vless_reality_outbound(
        tag: str, server: str, sni: str, client_uuid: str, *, port: int = 443,
    ) -> Dict[str, Any]:
        """Региональный VLESS+REALITY аутбаунд: raw TCP, SNI флота, Vision."""
        outbound: Dict[str, Any] = {
            "type": "vless",
            "tag": tag,
            "server": server,
            "server_port": port,
            "uuid": client_uuid,
            "packet_encoding": "xudp",
            "tls": {
                "enabled": True,
                "server_name": sni,
                "utls": {"enabled": True, "fingerprint": "firefox"},
                "reality": {
                    "enabled": True,
                    "public_key": settings.auto_pick_reality_public_key.strip(),
                    "short_id": settings.auto_pick_reality_short_id.strip(),
                },
            },
        }
        flow = settings.auto_pick_reality_flow.strip()
        if flow:
            outbound["flow"] = flow
        return outbound

    @staticmethod
    def _build_trojan_ws_outbound(
        tag: str, server: str, password: str, *, sni: str = "",
        server_port: int = 443, ws_path: str = "",
    ) -> Dict[str, Any]:
        server_name = sni or server
        return {
            "type": "trojan",
            "tag": tag,
            "server": server,
            "server_port": server_port,
            "password": password,
            "tls": {
                "enabled": True,
                "server_name": server_name,
                "alpn": ["http/1.1"],
            },
            "transport": {
                "type": "ws",
                "path": ws_path or settings.trojan_ws_path,
                "headers": {"Host": server_name},
            },
        }

    @staticmethod
    def _protocol_tag(region_code: str, protocol: str) -> str:
        return f"route:{region_code.upper()}:{protocol.upper()}"

    @staticmethod
    def _optional_awg_endpoint(config, client_ip):
        if not isinstance(config, str):
            raise TypeError("AWG config must be text")
        fields = {}
        section = ""
        for raw_line in config.splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line
                continue
            key, separator, value = line.partition("=")
            if not separator:
                raise ValueError("Malformed AWG field")
            fields[(section, key.strip())] = value.strip()
        private_key = fields.get(("[Interface]", "PrivateKey"), "")
        public_key = fields.get(("[Peer]", "PublicKey"), "")
        endpoint = fields.get(("[Peer]", "Endpoint"), "")
        if not private_key or not public_key or not endpoint:
            raise ValueError("Incomplete AWG config")
        for key in (private_key, public_key):
            try:
                decoded_key = base64.b64decode(key, validate=True)
            except (binascii.Error, ValueError) as error:
                raise ValueError("Invalid AWG key") from error
            if len(decoded_key) != 32:
                raise ValueError("Invalid AWG key length")
        address = str(ipaddress.ip_interface(str(client_ip or "10.8.0.2")))
        host, separator, port_text = endpoint.rpartition(":")
        if not separator:
            host, port_text = endpoint, "51820"
        host = host.strip("[]")
        port = int(port_text)
        relay = AWG_RELAY_PORTS.get((host.lower(), port))
        if relay:
            host, port = "ru.deytt.space", relay
        if not host or any(char.isspace() for char in host) or not 1 <= port <= 65535:
            raise ValueError("Invalid AWG endpoint")
        return {
            "type": "wireguard", "tag": "vpn основной (amneziawg)",
            "system": False, "mtu": 1280,
            "address": [address],
            "private_key": private_key,
            "peers": [{
                "address": host, "port": port, "public_key": public_key,
                "allowed_ips": ["0.0.0.0/0"], "persistent_keepalive_interval": 25,
            }],
        }

    async def generate_singbox_subscription(
        self, tg_id: Optional[int], db, password_override: Optional[str] = None,
        *, xray_routes: bool = False,
    ) -> Optional[Dict]:
        """
        Генерирует ПОЛНЫЙ Sing-box JSON конфиг для Happ/Hiddify:
        - inbounds (tun + mixed для локального прокси)
        - outbounds (Hysteria2 + AmneziaWG + direct)
        - dns (удалённый через прокси + локальный)
        - route (правила маршрутизации)

        Формат совместим с Happ, Hiddify, sing-box core.
        Никакие секреты не хардкодятся — всё подтягивается из БД/конфигов.

        Args:
            tg_id: Telegram ID пользователя (None для admin-клиентов)
            db: Database connection
            password_override: Пароль для Hysteria2 (для admin-клиентов без tg_id)

        Индивидуальная блокировка: использует sub_token пользователя как пароль
        для Hysteria2 outbounds. При удалении клиента sub_token перестаёт работать.
        """
        try:
            # Получаем данные сервера
            def _read_stripped(path: str) -> str:
                with open(path, encoding="utf-8") as handle:
                    return handle.read().strip()

            ep = await asyncio.to_thread(_read_stripped, settings.server_endpoint)
            srv_ip = ep.split(":")[0] if ":" in ep else ep

            # Используем домен из vpn_endpoint_host для TLS проверки
            srv_domain = settings.vpn_endpoint_host or srv_ip

            # Определяем пароль для Hysteria2
            # Приоритет: password_override > sub_token из БД > settings.hysteria_password
            hysteria_password = settings.hysteria_password
            if password_override:
                hysteria_password = password_override
            elif tg_id:
                user_row = await (await db.execute(
                    "SELECT sub_token FROM tg_users WHERE tg_id=?", (tg_id,)
                )).fetchone()
                if user_row and user_row[0]:
                    hysteria_password = user_row[0]

            outbounds = []
            endpoints = []
            proxy_tags = []  # Теги прокси-аутбаундов для route rules
            route_members: Dict[str, List[str]] = {}

            # === 1. First-party VLESS/Trojan/Hysteria route catalog ===
            hysteria_profiles = await self.get_profiles(db, protocol="hysteria2", force_refresh=True)
            selected_profile = next(
                (
                    profile for profile in hysteria_profiles
                    if str(profile.get("name", "")) == settings.happ_hysteria_profile
                ),
                None,
            )
            if selected_profile is None:
                raise ValueError(
                    f"HAPP_HYSTERIA_PROFILE={settings.happ_hysteria_profile!r} is not active"
                )

            sub_token = hysteria_password
            namespace = uuid.UUID(settings.vless_uuid_namespace)
            client_uuid = str(uuid.uuid5(namespace, sub_token))
            trojan_password = str(uuid.uuid5(namespace, f"trojan:{sub_token}"))
            edge_obfs_config = self._get_edge_obfs_config(hysteria_profiles)
            primary_ports = {}
            if settings.hysteria_primary_port_override:
                primary_ports[settings.happ_hysteria_profile] = settings.hysteria_primary_port_override
            primary_certificate = ""
            if settings.hysteria_primary_include_cert_pin:
                primary_certificate = await asyncio.to_thread(
                    _read_stripped, settings.hysteria_cert
                )
                if "-----BEGIN CERTIFICATE-----" not in primary_certificate:
                    raise ValueError("Primary Hysteria certificate is not valid PEM")
            regions = [{
                "label": self._short_region_label("🇵🇱"),
                "hysteria_host": settings.hysteria_endpoint_host.strip() or srv_domain,
                "hysteria_front_host": settings.hysteria_primary_front_host.strip(),
                "hysteria_sni_host": settings.hysteria_primary_sni_host.strip(),
                "vless_host": settings.vless_cdn_host.strip() or srv_domain,
                "vless_front_host": "",
                "vless_transport": settings.vless_primary_transport or settings.vless_transport,
                "trojan_host": settings.trojan_endpoint_host.strip(),
                "include_obfs": settings.hysteria_primary_include_obfs,
                "hysteria_certificate": primary_certificate,
                "hysteria_port_overrides": primary_ports,
            }, *self._get_additional_edge_nodes()]
            regions_by_code: Dict[str, Dict[str, Any]] = {}

            for region in regions:
                label = self._short_region_label(region["label"])
                region_code = label.rsplit(" ", 1)[-1].upper()
                if len(region_code) != 2 or not region_code.isascii() or not region_code.isalpha():
                    continue
                regions_by_code.setdefault(region_code, region)
                members = route_members.setdefault(region_code, [])

                vless_transport = str(region.get("vless_transport") or "ws").lower()
                tcp_relay_host = str(region.get("tcp_relay_host") or "").strip()
                tcp_relay_port = int(region.get("tcp_relay_port") or 443)
                vless_server = tcp_relay_host or str(
                    region.get("vless_front_host") or region["vless_host"]
                )
                regional_port = tcp_relay_port if tcp_relay_host else 443
                vless_tag = self._protocol_tag(region_code, "vless")
                if vless_transport == "reality":
                    # shortcut: sing-box 1.13.4 fails reality verification against Xray 26.11.9,
                    # so emit working VLESS+WS for sing-box clients while xray_routes keeps XHTTP.
                    ws_sni = (
                        tcp_relay_host if tcp_relay_host.endswith("-ingress.deytt.space")
                        else str(region["vless_host"]) if tcp_relay_host
                        else vless_server
                    )
                    outbounds.append(self._build_vless_ws_outbound(
                        vless_tag, vless_server, ws_sni, client_uuid,
                        server_port=regional_port,
                        ws_path=self._regional_ws_path({**region, "vless_transport": "ws"}, "vless"),
                    ))
                    members.append(vless_tag)
                elif vless_transport == "ws" or (vless_transport == "xhttp" and tcp_relay_host):
                    # Relayed edge nodes also serve WS for sing-box clients.
                    vless_sni = (
                        str(region["vless_host"])
                        if tcp_relay_host else vless_server
                    )
                    outbounds.append(self._build_vless_ws_outbound(
                        vless_tag, vless_server, vless_sni, client_uuid,
                        server_port=regional_port,
                        ws_path=self._regional_ws_path(region, "vless"),
                    ))
                    members.append(vless_tag)

                trojan_origin = str(region.get("trojan_host") or "").strip()
                trojan_server = (
                    tcp_relay_host if tcp_relay_host and trojan_origin
                    else trojan_origin
                )
                if trojan_server:
                    trojan_tag = self._protocol_tag(region_code, "trojan")
                    outbounds.append(self._build_trojan_ws_outbound(
                        trojan_tag, trojan_server, trojan_password,
                        sni=trojan_origin if tcp_relay_host else "",
                        server_port=regional_port,
                        ws_path=self._regional_ws_path(region, "trojan"),
                    ))
                    members.append(trojan_tag)

                chain_host = str(region.get("chain_trojan_host") or "").strip()
                chain_path = str(region.get("chain_trojan_path") or "").strip()
                if region_code == "RU" and chain_host and chain_path:
                    chain_tag = self._protocol_tag("RU-DE", "chain")
                    outbounds.append(self._build_trojan_ws_outbound(
                        chain_tag,
                        chain_host,
                        trojan_password,
                        ws_path=chain_path,
                    ))
                    proxy_tags.append(chain_tag)

                hysteria_tag = self._protocol_tag(region_code, "hysteria2")
                hysteria_config = dict(selected_profile.get("config", {}))
                if not region.get("include_obfs"):
                    hysteria_config.pop("obfs", None)
                    hysteria_config.pop("obfs_password", None)
                elif edge_obfs_config:
                    hysteria_config.update(edge_obfs_config)
                hysteria_endpoint = str(
                    region.get("hysteria_front_host") or region["hysteria_host"]
                )
                explicit_hysteria_sni = str(region.get("hysteria_sni_host") or "")
                if explicit_hysteria_sni:
                    hysteria_sni = explicit_hysteria_sni
                elif region_code == "PL":
                    hysteria_sni = str(
                        hysteria_config.get("sni") or region["hysteria_host"]
                    )
                else:
                    hysteria_sni = str(region["hysteria_host"])
                port = region.get("hysteria_port_overrides", {}).get(
                    str(selected_profile.get("name", "")),
                    selected_profile.get("port", settings.hy_port),
                )
                outbounds.append(self._build_hysteria2_outbound(
                    hysteria_tag,
                    hysteria_endpoint,
                    port,
                    hysteria_password,
                    hysteria_sni,
                    hysteria_config,
                    certificate=str(region.get("hysteria_certificate") or ""),
                ))
                members.append(hysteria_tag)

            tuic_uuid = settings.tuic_uuid.strip()
            tuic_password = settings.tuic_password
            if bool(tuic_uuid) != bool(tuic_password):
                raise ValueError("TUIC credentials are incomplete")
            if tuic_uuid and tuic_password:
                for region_code, _server, _server_port in TUIC_ROUTES:
                    if region_code != "PL" and region_code not in route_members:
                        continue
                    tag = f"route:{region_code}:TUIC"
                    outbounds.append(build_tuic_outbound(
                        region_code,
                        tag=tag,
                        region=regions_by_code.get(region_code, {}),
                    ))
                    route_members.setdefault(region_code, []).append(tag)

            # Country selectors prefer the stable WS transport and fall back to
            # the other protocols without exposing implementation-only nodes.
            for region_code, members in route_members.items():
                if not members:
                    continue
                route_tag = f"route:{region_code}"
                outbounds.append({
                    "type": "selector",
                    "tag": route_tag,
                    "outbounds": members,
                    "default": members[0],
                })
                proxy_tags.append(route_tag)

            # Auto-pick tests concrete European first-party transports (excluding domestic RU).
            # Prioritize Germany (DE) first, then FI, IT, and NL.
            auto_pick_tag = "🇪🇺 автоподбор"
            auto_pick_outbounds = []
            for region in ("DE", "FI", "IT", "PL"):
                if region in route_members:
                    auto_pick_outbounds.extend(route_members[region])
            if auto_pick_outbounds:
                outbounds.insert(0, {
                    "type": "urltest",
                    "tag": auto_pick_tag,
                    "outbounds": auto_pick_outbounds,
                    "url": "https://www.gstatic.com/generate_204",
                    "interval": "30s",
                    "idle_timeout": "30s",
                    "tolerance": 50,
                })
                proxy_tags.insert(0, auto_pick_tag)

            # === 2. AmneziaWG (если есть активный клиент у пользователя) ===
            awg_client_row = await (await db.execute(
                "SELECT config, ip_address FROM clients WHERE tg_id=? AND type='wireguard' AND is_active=1 LIMIT 1",
                (tg_id,)
            )).fetchone()

            if awg_client_row and awg_client_row[0]:
                # Legacy AWG is optional. A damaged stored config must not
                # discard the independently generated primary route catalog.
                try:
                    awg_endpoint = self._optional_awg_endpoint(
                        awg_client_row[0], awg_client_row[1]
                    )
                except (ValueError, TypeError):
                    logger.warning("[SINGBOX] Ignoring malformed optional legacy AWG config")
                else:
                    endpoints.append(awg_endpoint)
                    proxy_tags.insert(0, awg_endpoint["tag"])

            # Автоподбор должен оставаться первым пунктом даже при наличии AWG.
            if auto_pick_outbounds:
                auto_pick_outbound = next(
                    outbound for outbound in outbounds if outbound.get("tag") == auto_pick_tag
                )
                outbounds.remove(auto_pick_outbound)
                outbounds.insert(0, auto_pick_outbound)
                proxy_tags.remove(auto_pick_tag)
                proxy_tags.insert(0, auto_pick_tag)

            # === 3. Zapret сервер для YouTube/Discord (если настроен) ===
            zapret_tag = ""
            zapret_ip = getattr(settings, 'zapret_server_ip', '') or os.environ.get('ZAPRET_SERVER_IP', '')
            zapret_port = int(getattr(settings, 'zapret_server_port', 0) or os.environ.get('ZAPRET_SERVER_PORT', '0'))
            zapret_password = getattr(settings, 'zapret_server_password', '') or os.environ.get('ZAPRET_SERVER_PASSWORD', '')
            zapret_sni = getattr(settings, 'zapret_server_sni', '') or os.environ.get('ZAPRET_SERVER_SNI', 'www.youtube.com')

            if zapret_ip and zapret_port and zapret_password:
                zapret_tag = "zapret (youtube/discord)"
                zapret_outbound = {
                    "type": "hysteria2",
                    "tag": zapret_tag,
                    "server": zapret_ip,
                    "server_port": zapret_port,
                    "password": zapret_password,
                    "tls": {
                        "enabled": True,
                        "server_name": zapret_sni,
                        "insecure": True
                    },
                    "up_mbps": 100,
                    "down_mbps": 100
                }
                outbounds.append(zapret_outbound)
                # Не добавляем в proxy_tags — zapret используется только для конкретных доменов

            if not outbounds and not endpoints:
                return None

            # Добавляем служебные аутбаунды
            outbounds.append({"type": "direct", "tag": "direct"})
            outbounds.append({"type": "block", "tag": "block"})

            # Определяем первый прокси-тег для selector/urltest
            default_proxy = proxy_tags[0] if proxy_tags else "direct"

            # === Полный Sing-box конфиг ===
            singbox_config = {
                "log": {
                    "level": "info",
                    "timestamp": True
                },
                "inbounds": [
                    {
                        "type": "tun",
                        "tag": "tun-in",
                        "interface_name": "sing-tun",
                        "address": ["172.19.0.1/30"],
                        "dns_mode": "hijack",
                        "auto_route": True,
                        "strict_route": False,
                        "stack": "system"
                    },
                    {
                        "type": "mixed",
                        "tag": "mixed-in",
                        "listen": "127.0.0.1",
                        "listen_port": 2080
                    }
                ],
                "outbounds": outbounds,
                "dns": {
                    "servers": [
                        {
                            "type": "udp",
                            "tag": "remote-dns",
                            "server": "1.1.1.1",
                            "server_port": 53,
                            "detour": default_proxy
                        },
                        {
                            "type": "udp",
                            "tag": "google-dns",
                            "server": "8.8.8.8",
                            "server_port": 53,
                            "detour": default_proxy
                        },
                        {
                            # Bootstrap proxy hostnames through the client's
                            # physical-network resolver, outside the tunnel.
                            "type": "local",
                            "tag": "local-dns"
                        }
                    ],
                    "rules": [
                        {
                            # .xn--p1ai — punycode-форма зоны .рф: запросы ядро
                            # получает уже в ASCII, юникод-литерал не сработает.
                            "domain_suffix": [".ru", ".su", ".рф", ".xn--p1ai"],
                            "action": "route",
                            "server": "local-dns"
                        },
                        {
                            "domain_keyword": ["telegram", "t.me", "tgme"],
                            "action": "route",
                            "server": "remote-dns"
                        },
                        {
                            "rule_set": ["geosite-ru"],
                            "action": "route",
                            "server": "local-dns"
                        }
                    ],
                    "final": "remote-dns",
                    "strategy": "prefer_ipv4"
                },
                "route": {
                    "rule_set": [
                        {
                            "tag": "geosite-ru",
                            "type": "remote",
                            "format": "binary",
                            "url": SINGBOX_GEOSITE_URL,
                            "download_detour": "direct",
                            "update_interval": "7d",
                        },
                        {
                            "tag": "geoip-ru",
                            "type": "remote",
                            "format": "binary",
                            "url": SINGBOX_GEOIP_URL,
                            "download_detour": "direct",
                            "update_interval": "7d",
                        },
                    ],
                    "rules": [
                        # sing-box 1.11+ moved inbound sniffing into route actions.
                        {"action": "sniff"},
                        {
                            "protocol": "dns",
                            "action": "hijack-dns"
                        },
                        {
                            "ip_is_private": True,
                            "outbound": "direct"
                        },
                        *([
                            {
                                "domain": ["deytt.space"],
                                "outbound": default_proxy
                            }
                        ] if default_proxy != "direct" else []),
                        # Раздельное туннелирование: RU-перечень владельца аккаунта
                        # идёт мимо VPN и не тратит квоту. domain_suffix в sing-box
                        # совпадает по границе метки: mail.ru покрывает *.mail.ru.
                        {
                            "domain_suffix": list(DIRECT_BYPASS_DOMAINS),
                            "outbound": "direct"
                        },
                        {
                            "rule_set": ["geosite-ru", "geoip-ru"],
                            "outbound": "direct"
                        },
                        # Zapret route: YouTube/Discord → zapret сервер (если настроен)
                        *([
                            {
                                "domain_suffix": [d.strip() for d in (os.environ.get('ZAPRET_DOMAINS', 'youtube.com,googlevideo.com,discord.com,discord.gg,discordapp.com,discordapp.net,discord.media,discordcdn.com,gateway.discord.gg,cdn.discordapp.com,media.discordapp.net,voice.discord.gg,twitch.tv').split(','))],
                                "outbound": zapret_tag
                            }
                        ] if zapret_tag else [])
                        # ВЕСЬ остальной трафик → через VPN (final = default_proxy)
                        # Кроме приватных сетей и DIRECT_BYPASS_DOMAINS выше.
                    ],
                    "final": default_proxy,
                    "auto_detect_interface": True,
                    "default_domain_resolver": "local-dns"
                }
            }
            if endpoints:
                singbox_config["endpoints"] = endpoints
            if xray_routes and settings.vless_xhttp_routes:
                singbox_config["deytt"] = {
                    "xray_routes": {
                        "version": 1,
                        "routes": {
                            self._protocol_tag(region, "vless"): {
                                "protocol": "vless",
                                "transport": "xhttp",
                                "host": entry.host,
                                "port": entry.port,
                                "sni": entry.sni,
                                "uuid": client_uuid,
                                "path": settings.vless_xhttp_path,
                                "mode": entry.mode,
                                "alpn": ["h2"],
                                "fingerprint": VLESS_TLS_FINGERPRINT,
                            }
                            for region, entry in settings.vless_xhttp_routes.items()
                            if region == "auto" or region.upper() in route_members
                        },
                    },
                }

            policy_raw = os.environ.get("CLIENT_POLICY_JSON", "").strip()
            if policy_raw:
                try:
                    policy_obj = json.loads(policy_raw)
                    if isinstance(policy_obj, dict):
                        deytt_ext = singbox_config.setdefault("deytt", {})
                        if isinstance(deytt_ext, dict):
                            deytt_ext["client_policy"] = policy_obj
                except ValueError as exc:
                    logger.warning("[CLIENT POLICY] invalid CLIENT_POLICY_JSON: %s", exc)
            attach_route_hops(singbox_config)
            return singbox_config

        except Exception as e:
            logger.error("[SINGBOX GEN ERR] %s", e, exc_info=True)
            return None
