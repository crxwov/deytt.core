"""Route group extracted from the legacy admin router: subscriptions."""

import hmac
import os
from copy import deepcopy
from urllib.parse import quote, urlencode

from app.external_probe import probe_subscription_token
from app.vpn_diagnostics import mark_vpn_outcome
from app._protocols.subscriptions.singbox import TUIC_ROUTES, build_tuic_outbound
from app.tariff_catalog import resolve_effective_device_limit
from app._protocols.subscriptions.singbox import attach_route_hops
from app.personal_anytls import ANYTLS_NODES, add_personal_anytls
from app.personal_l3ap import add_l3ap_routes
from app.personal_lte import (
    apply_lte_profile,
    lte_monthly_limit,
    lte_monthly_usage,
    lte_xray_metadata,
)
from ._shared.app_devices import authorize_app_device, is_app_device_request

from .shared import (
    HTMLResponse,
    JSONResponse,
    Request,
    StarletteResponse,
    _active_server_host_for_connection,
    _amnezia_endpoint_port,
    _amnezia_server_host,
    _clash_headers,
    _create_happ_deep_link,
    _escape_like,
    _happ_blocked_device_uri,
    _happ_body_preamble,
    _happ_device_is_allowed,
    _happ_device_is_blocked,
    _happ_device_limit_uri,
    _happ_headers,
    _happ_profile_title,
    _happ_subscription_announcement,
    _happ_userinfo,
    _happ_userinfo_for_clients,
    _is_browser_request,
    _is_clash_subscription_client,
    _is_vpn_subscription_client,
    _load_amnezia_config,
    _record_happ_device,
    _subscription_expire_ts,
    _subscription_is_active,
    _subscription_url_for_request,
    db,
    json,
    logger,
    os,
    protocols,
    re,
    settings,
    templates,
    urllib,
)
from ._shared.subscriptions import _has_explicit_vpn_client_signal


def _blocked_happ_device_response(fmt: str):
    headers = {"Cache-Control": "no-store", "X-Deytt-Device-Blocked": "1"}
    if fmt == "singbox":
        return JSONResponse({
            "log": {"level": "info"},
            "inbounds": [],
            "outbounds": [{"type": "direct", "tag": "direct"}],
            "route": {"rules": []},
        }, status_code=200, headers=headers)
    title = "Device disabled"
    userinfo = "upload=0; download=0; total=0; expire=0"
    if fmt == "clash":
        return StarletteResponse(
            content=protocols.generate_clash_empty_subscription("устройство заблокировано"),
            status_code=200,
            media_type="text/yaml; charset=utf-8",
            headers={**_clash_headers("deytt.", userinfo), **headers},
        )
    headers.update(_happ_headers(title, userinfo))
    lines = _happ_body_preamble(title, userinfo)
    lines.append(_happ_blocked_device_uri())
    return StarletteResponse(
        content="\n".join(lines),
        status_code=200,
        media_type="text/plain; charset=utf-8",
        headers=headers,
    )


_AMNEZIA_PROFILE_DESCRIPTION_RE = re.compile(
    r"deytt(?:\./(?:start|plus|pro|family|max|ultra|custom))?(?: @[A-Za-z0-9_]{1,32})?"
)


def _external_probe_tuic_uris() -> list[str]:
    if not settings.tuic_uuid.strip() and not settings.tuic_password:
        return []
    regions_by_code = {}
    for region in protocols._get_additional_edge_nodes():
        label = protocols._short_region_label(str(region.get("label", "")))
        region_code = label.rsplit(" ", 1)[-1].upper()
        regions_by_code.setdefault(region_code, region)
    uris = []
    for region_code, _server, _server_port in TUIC_ROUTES:
        outbound = build_tuic_outbound(
            region_code, region=regions_by_code.get(region_code, {}),
        )
        query = {
            "sni": outbound["tls"]["server_name"],
            "alpn": ",".join(outbound["tls"]["alpn"]),
            "congestion_control": outbound["congestion_control"],
            "udp_relay_mode": outbound["udp_relay_mode"],
            "zero_rtt_handshake": "1" if outbound["zero_rtt_handshake"] else "0",
            "heartbeat": outbound["heartbeat"],
        }
        if "initial_packet_size" in outbound:
            query["initial_packet_size"] = str(outbound["initial_packet_size"])
            query["disable_path_mtu_discovery"] = (
                "1" if outbound.get("disable_path_mtu_discovery") else "0"
            )
        userinfo = (
            f"{quote(outbound['uuid'], safe='')}:"
            f"{quote(outbound['password'], safe='')}"
        )
        region = ("usa" if region_code == "US" else region_code.lower())
        country_flag = {"pl": "🇵🇱", "nl": "🇳🇱", "de": "🇩🇪", "fi": "🇫🇮", "it": "🇮🇹", "ru": "🇷🇺", "usa": "🇺🇸"}.get(region, "🌐")
        fragment = quote(f"{country_flag} {region} • tuic", safe="")
        uris.append(
            f"tuic://{userinfo}@{outbound['server']}:{outbound['server_port']}?"
            f"{urlencode(query)}#{fragment}"
        )
    return uris


def _external_probe_anytls_uris() -> list[str]:
    uris: list[str] = []
    country_flags = {"pl": "🇵🇱", "nl": "🇳🇱", "de": "🇩🇪", "fi": "🇫🇮", "it": "🇮🇹", "ru": "🇷🇺", "usa": "🇺🇸"}
    for region_code, host, port, sni, variable in ANYTLS_NODES:
        password = os.environ.get(variable)
        if not password:
            continue
        region = "usa" if region_code == "US" else region_code.lower()
        flag = country_flags.get(region, "🌐")
        fragment = quote(f"{flag} {region} • anytls", safe="")
        uris.append(f"anytls://{quote(password, safe='')}@{host}:{port}?{urlencode({'sni': sni})}#{fragment}")
    return uris


def _amnezia_profile_description(name: str) -> str:
    """Accept only bot-generated tariff and Telegram username labels."""
    candidate = str(name or "").strip()
    return candidate if _AMNEZIA_PROFILE_DESCRIPTION_RE.fullmatch(candidate) else "deytt"


def _amnezia_configs(state: dict) -> list[dict]:
    """Return normalized configs used by both bundle and single-server links."""
    configs = state.get("configs") or []
    if configs:
        return configs
    if state.get("config"):
        return [{
            "config": state["config"],
            "host": _amnezia_server_host(state["config"]),
            "port": state.get("port", _amnezia_endpoint_port(state["config"])),
        }]
    return []


def _amnezia_server_catalog(version: str = "31") -> list[dict]:
    """Return only explicitly configured server metadata for one generation."""
    setting_name = "awg31_servers_json" if version == "31" else "awg15_servers_json"
    try:
        raw = json.loads(getattr(settings, setting_name, "[]") or "[]")
    except (TypeError, json.JSONDecodeError):
        raw = []
    if not isinstance(raw, list):
        return []
    catalog = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            port = int(item.get("port"))
        except (TypeError, ValueError):
            continue
        host = str(item.get("host") or "").strip()
        server_id = str(item.get("id") or "").strip().lower()
        if not host or not server_id or not 1 <= port <= 65535:
            continue
        catalog.append({
            "id": server_id,
            "short_label": str(item.get("short_label") or server_id).strip().upper(),
            "label": str(item.get("label") or server_id).strip(),
            "action_label": str(
                item.get("action_label")
                or f"добавить {str(item.get('label') or server_id).strip().lower()} сервер"
            ).strip(),
            "host": host,
            "port": port,
        })
    return catalog


def _amnezia_server_meta(item: dict, index: int, version: str = "31") -> dict:
    """Attach stable catalog identity to one validated stored endpoint."""
    host = str(item.get("host") or "").strip()
    try:
        port = int(item.get("port"))
    except (TypeError, ValueError):
        port = 0
    relayed = {51826: "nl", 51827: "nl", 51836: "pl", 51837: "pl", 51832: "fi", 51833: "fi", 51834: "us", 51835: "us"}
    for server in _amnezia_server_catalog(version):
        if host == "ru.deytt.space" and relayed.get(port) == server["id"]:
            return {**server, **item}
        if server["host"].lower() == host.lower() and server["port"] == port:
            return {**item, **server}
        # Сопоставляем старые прямые эндпоинты Италии и Германии с записью каталога
        if server.get("id") == "it" and (
            (host.lower() in ("it.deytt.space", os.getenv("LEGACY_IT_IP", ""), "tr-it.deytt.space")
             and port in (51824, 51825, 51828, 51829))
        ):
            return {**item, **server}
        if server.get("id") == "de" and (
            (host.lower() in ("de.deytt.space", *[x.strip() for x in os.getenv("LEGACY_DE_IPS", "").split(",") if x.strip()]) and port in (51824, 51825))
            or (host.lower() == "ru.deytt.space" and port in (51830, 51831))
        ):
            return {**item, **server}
    label = _amnezia_server_label(item, index, version)
    short_labels = {
        "польша": "PL",
        "нидерланды": "NL",
        "германия": "DE",
        "финляндия": "FI",
        "россия": "RU",
        "италия": "IT",
        "сша": "US",
    }
    short_label = short_labels.get(label.lower(), f"S{index + 1}")
    server_id = "it" if short_label == "IT" else f"server-{index + 1}"
    return {
        **item,
        "id": server_id,
        "short_label": short_label,
        "label": label,
        "action_label": f"добавить {label.lower()} сервер",
        "host": host,
        "port": port,
    }


def _amnezia_server_profile_name(
    item: dict, description: str, index: int, version: str = "31"
) -> str:
    """Build the visible Amnezia profile name from trusted server metadata."""
    meta = _amnezia_server_meta(item, index, version)
    return f"{meta['short_label']} · {description}"


def _amnezia_server_manifest(configs: list[dict], version: str) -> list[dict]:
    """Expose only stable, non-secret server presentation to first-party clients."""
    return [
        {
            "id": meta["id"],
            "label": meta["label"],
            "short_label": meta["short_label"],
        }
        for index, item in enumerate(configs)
        for meta in [_amnezia_server_meta(item, index, version)]
    ]


def _select_amnezia_server(
    configs: list[dict], server: int | None = None, server_id: str | None = None,
    version: str = "31",
) -> tuple[int, dict]:
    if server_id:
        normalized = server_id.strip().lower()
        for index, item in enumerate(configs):
            meta = _amnezia_server_meta(item, index, version)
            if str(meta["id"]).lower() == normalized:
                return index, item
        raise LookupError("Amnezia server id is out of range")
    if server is not None:
        if server < 0 or server >= len(configs):
            raise LookupError("Amnezia server index is out of range")
        return server, configs[server]
    raise LookupError("Amnezia server is not selected")


def _amnezia_server_label(item: dict, index: int, version: str = "31") -> str:
    """Resolve a stable human label without exposing a client name as a server."""
    host = str(item.get("host") or "").strip()
    port = item.get("port")
    endpoint = f"{host}:{port}" if host and port else host
    for server in _amnezia_server_catalog(version):
        if server["host"].lower() == host.lower() and server["port"] == port:
            return server["label"]
        if server.get("id") == "it" and (
            (host.lower() in ("it.deytt.space", os.getenv("LEGACY_IT_IP", ""), "tr-it.deytt.space")
             and port in (51824, 51825, 51828, 51829))
        ):
            return server["label"]
        if server.get("id") == "de" and (
            (host.lower() in ("de.deytt.space", *[x.strip() for x in os.getenv("LEGACY_DE_IPS", "").split(",") if x.strip()]) and port in (51824, 51825))
            or (host.lower() == "ru.deytt.space" and port in (51830, 51831))
        ):
            return server["label"]
    try:
        labels = json.loads(settings.awg_server_labels_json or "{}")
    except (TypeError, json.JSONDecodeError):
        labels = {}
    if isinstance(labels, dict):
        label = labels.get(endpoint) or labels.get(host)
        if label:
            return str(label)
    return f"сервер {index + 1}"


def _amnezia_vpn_key(
    state: dict,
    description: str,
    server: int | None = None,
    server_id: str | None = None,
    version: str | None = None,
) -> str:
    """Convert one selected config or the validated multi-server bundle."""
    version = version or str(state.get("version") or "31")
    configs = _amnezia_configs(state)
    if server is not None or server_id:
        index, item = _select_amnezia_server(
            configs, server, server_id, version=version
        )
        description = _amnezia_server_profile_name(
            item, description, index, version
        )
        config_text = str(item.get("config") or "")
        converter_args = (
            config_text,
            str(item.get("host") or _amnezia_server_host(config_text)),
            item.get("port", _amnezia_endpoint_port(config_text)),
        )
        return (
            protocols.awg_config_to_vpn_key(*converter_args, description)
            if description != "deytt"
            else protocols.awg_config_to_vpn_key(*converter_args)
        )
    if len(configs) > 1:
        named_configs = [
            {
                **item,
                "description": _amnezia_server_profile_name(
                    item, description, index, version
                ),
            }
            for index, item in enumerate(configs)
        ]
        return protocols.awg_configs_to_vpn_key(named_configs, description)
    config_text = configs[0]["config"]
    converter_args = (
        config_text,
        _amnezia_server_host(config_text),
        configs[0].get("port", _amnezia_endpoint_port(config_text)),
    )
    return (
        protocols.awg_config_to_vpn_key(*converter_args, description)
        if description != "deytt"
        else protocols.awg_config_to_vpn_key(*converter_args)
    )



_TRIAL_USERS: dict[int, dict[str, str]] = {}


def _inject_trial_de2_happ(tg_id, uris):
    creds = _TRIAL_USERS.get(tg_id)
    if not creds:
        return
    token = creds["sub_token"]
    trojan_pass = creds["trojan_pass"]
    vless_uuid = creds["vless_uuid"]
    host = os.getenv("DE2_SERVER_HOST", "").strip()
    obfs_password = os.getenv("DE2_HYSTERIA_OBFS_PASSWORD", "").strip()
    reality_pbk = os.getenv("DE2_REALITY_PBK", "").strip()
    reality_sid = os.getenv("DE2_REALITY_SID", "").strip()
    if not (host and obfs_password and reality_pbk and reality_sid):
        return
    trial_nodes = [
        f"hy2://{token}@{host}:18443?sni=de.deytt.space&obfs=salamander&obfs-password={obfs_password}&port=18443,20000-50000&mportHopInt=30#%F0%9F%87%A9%F0%9F%87%AA%20%5B%E2%9A%A1%5D%20%20de-2%20%E2%80%A2%20hysteria%20%28speed%29",
        f"trojan://{trojan_pass}@{host}:443?security=tls&sni=de.deytt.space#%F0%9F%87%A9%F0%9F%87%AA%20%5B%E2%9A%A1%5D%20%20de-2%20%E2%80%A2%20trojan%20%28speed%29",
        f"vless://{vless_uuid}@{host}:8444?type=xhttp&security=reality&encryption=none&pbk={reality_pbk}&sid={reality_sid}&sni=www.google.de&fp=firefox&path=%2Fapi%2Fv2%2Fstream-events&mode=auto#%F0%9F%87%A9%F0%9F%87%AA%20%5B%E2%9A%A1%5D%20%20de-2%20%E2%80%A2%20xhttp%20%28speed%29",
    ]
    # Place right after de-1 nodes
    target_idx = -1
    for i, u in enumerate(uris):
        if ("%20de%20%E2%80%A2" in u or "de •" in u) and "de-2" not in u:
            target_idx = i
    if target_idx != -1:
        uris[target_idx + 1:target_idx + 1] = trial_nodes
    else:
        uris.extend(trial_nodes)


def _inject_trial_de2_singbox(tg_id, singbox_config):
    creds = _TRIAL_USERS.get(tg_id)
    if not creds or not isinstance(singbox_config, dict):
        return
    host = os.getenv("DE2_SERVER_HOST", "").strip()
    obfs_password = os.getenv("DE2_HYSTERIA_OBFS_PASSWORD", "").strip()
    if not (host and obfs_password):
        return
    token = creds["sub_token"]
    trojan_pass = creds["trojan_pass"]

    sb_outs = singbox_config.get("outbounds", [])
    trial_outbounds = []
    for original in sb_outs:
        tag = original.get("tag", "")
        if tag == "route:DE" and isinstance(original.get("outbounds"), list):
            if "route:RU-DE:CHAIN" in original["outbounds"]:
                original["outbounds"].remove("route:RU-DE:CHAIN")
        if tag not in {"route:DE:HYSTERIA2", "route:DE:TROJAN"}:
            continue
        o = deepcopy(original)
        o["tag"] = tag.replace("route:DE:", "route:DE:TRIAL_", 1)
        if tag == "route:DE:HYSTERIA2":
            o["server"] = host
            o["password"] = token
            o["tls"] = {"enabled": True, "server_name": "de.deytt.space"}
            o["up_mbps"] = 500
            o["down_mbps"] = 500
            o["server_ports"] = ["18443:18443", "20000:50000"]
            o["hop_interval"] = "30s"
            o["obfs"] = {
                "type": "salamander",
                "password": obfs_password,
            }
            o.pop("server_port", None)
        elif tag == "route:DE:TROJAN":
            o["type"] = "trojan"
            o["server"] = host
            o["server_port"] = 443
            o["password"] = trojan_pass
            o["tls"] = {"enabled": True, "server_name": "de.deytt.space"}
            o.pop("transport", None)
        trial_outbounds.append(o)
    # Trial nodes are explicit choices; keep normal routes and auto-select intact.
    sb_outs.extend(trial_outbounds)


def register(app):
    @app.get("/amnezia/token/{token}", response_class=HTMLResponse)
    async def amnezia_install_page(
        token: str,
        r: Request,
        name: str = "deytt",
        version: str = "31",
        server: int | None = None,
        server_id: str | None = None,
    ):
        """Персональная страница импорта выбранного AWG-поколения."""
        state = await _load_amnezia_config(token, version=version)
        if state["status"] == "invalid":
            return StarletteResponse(
                "ссылка не найдена",
                status_code=404,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        if state["status"] == "expired":
            return StarletteResponse(
                "подписка не активна",
                status_code=403,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )

        ready = state["status"] == "ready"
        vpn_url = ""
        open_url = ""
        server_links = []
        if ready:
            description = _amnezia_profile_description(name)
            vpn_url = _amnezia_vpn_key(state, description, version=version)
            open_url = str(r.url_for("open_amnezia_config", token=token))
            query = {}
            if description != "deytt":
                query["name"] = description
            query["version"] = version
            if query:
                open_url = f"{open_url}?{urllib.parse.urlencode(query)}"
            for index, item in enumerate(_amnezia_configs(state)):
                meta = _amnezia_server_meta(item, index, version)
                server_query = {"server_id": meta["id"]}
                if description != "deytt":
                    server_query["name"] = description
                server_query["version"] = version
                item_vpn_url = _amnezia_vpn_key(
                    state, description, server_id=meta["id"], version=version
                )
                item_download_url = ""
                if settings.allow_raw_config_download:
                    download_base = str(
                        r.url_for("download_amnezia_config", token=token)
                    )
                    download_query = dict(server_query)
                    item_download_url = (
                        f"{download_base}?{urllib.parse.urlencode(download_query)}"
                    )
                server_links.append({
                    "id": meta["id"],
                    "label": meta["label"],
                    "short_label": meta["short_label"],
                    "action_label": meta["action_label"],
                    "profile_name": _amnezia_server_profile_name(
                        item, description, index, version
                    ),
                    "open_url": (
                        f"{r.url_for('open_amnezia_config', token=token)}?"
                        f"{urllib.parse.urlencode(server_query)}"
                    ),
                    "vpn_url": item_vpn_url,
                    "download_url": item_download_url,
                })
        download_url = ""
        if ready and settings.allow_raw_config_download:
            download_url = str(r.url_for("download_amnezia_config", token=token))
            download_url = f"{download_url}?{urllib.parse.urlencode({'version': version})}"
        return templates.TemplateResponse(r, "amnezia_install.html", {
            "ready": ready,
            "version": version,
            "version_label": "amneziawg 3.1" if version == "31" else "amneziawg 1.5",
            "open_url": open_url,
            "vpn_url": vpn_url,
            "download_url": download_url,
            "server_links": server_links,
            "profile_name": "",
        }, headers={"Cache-Control": "no-store"})

    @app.get("/amnezia/token/{token}/open")
    async def open_amnezia_config(
        token: str,
        r: Request,
        name: str = "deytt",
        version: str = "31",
        server: int | None = None,
        server_id: str | None = None,
    ):
        """Показывает совместимый launcher для старых кнопок импорта."""
        state = await _load_amnezia_config(token, version=version)
        if state["status"] != "ready":
            status_code = 503 if state["status"] == "unavailable" else (403 if state["status"] == "expired" else 404)
            return StarletteResponse(
                "конфигурация недоступна",
                status_code=status_code,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )

        description = _amnezia_profile_description(name)
        try:
            vpn_key = _amnezia_vpn_key(
                state, description, server=server, server_id=server_id,
                version=version,
            )
        except LookupError:
            return StarletteResponse(
                "сервер не найден",
                status_code=404,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        download_url = ""
        if settings.allow_raw_config_download:
            download_base = str(r.url_for("download_amnezia_config", token=token))
            download_query = {}
            download_query["version"] = version
            if server_id:
                download_query["server_id"] = server_id
            elif server is not None:
                download_query["server"] = str(server)
            download_url = (
                f"{download_base}?{urllib.parse.urlencode(download_query)}"
                if download_query else download_base
            )
        return templates.TemplateResponse(r, "amnezia_install.html", {
            "ready": True,
            "version_label": "amneziawg 3.1" if version == "31" else "amneziawg 1.5",
            "open_url": vpn_key,
            "vpn_url": vpn_key,
            "server_links": [],
            "download_url": download_url,
            "profile_name": "",
        }, headers={"Cache-Control": "no-store"})

    @app.get("/amnezia/token/{token}/config")
    async def download_amnezia_config(
        token: str,
        version: str = "31",
        server: int | None = None,
        server_id: str | None = None,
    ):
        """Скачивание стандартного .conf для ручного импорта и AmneziaWG."""
        if not settings.allow_raw_config_download:
            return StarletteResponse(
                "не найдено",
                status_code=404,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        state = await _load_amnezia_config(token, version=version)
        if state["status"] != "ready":
            status_code = 503 if state["status"] == "unavailable" else (403 if state["status"] == "expired" else 404)
            return StarletteResponse(
                "конфигурация недоступна",
                status_code=status_code,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )

        try:
            configs = _amnezia_configs(state)
            if server is not None or server_id:
                _, selected = _select_amnezia_server(
                    configs, server, server_id, version=version
                )
                config_text = selected["config"]
            else:
                config_text = configs[0]["config"]
        except (IndexError, LookupError, TypeError):
            return StarletteResponse(
                "сервер не найден",
                status_code=404,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return StarletteResponse(
            config_text,
            status_code=200,
            media_type="text/plain; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": 'attachment; filename="deytt-amnezia.conf"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def _token_is_valid_for_happ_launcher(token: str) -> bool:
        if not token or len(token) > 128:
            return False
        if (
            getattr(db, "_pool", None) is None
            and "connect" not in getattr(db, "__dict__", {})
        ):
            return True
        async with db.connect() as d:
            user_row = await (await d.execute(
                "SELECT access_type, blocked_at, subscription_expires_at, subscription_tariff_code "
                "FROM tg_users WHERE sub_token=?",
                (token,),
            )).fetchone()
            if user_row:
                tariff_code = user_row[3] if len(user_row) > 3 else None
                if str(tariff_code or "").startswith(("proxy_only", "custom_0_")):
                    return False
                return bool(_subscription_is_active(user_row[0], user_row[1], user_row[2]))
            escaped_token = _escape_like(token)
            client_row = await (await d.execute(
                "SELECT config, tg_id FROM clients WHERE is_active=1 AND config LIKE ? ESCAPE '\\'",
                (f'%"{escaped_token}"%',),
            )).fetchone()
            if not client_row:
                return False
            try:
                cfg_data = json.loads(client_row[0]) if isinstance(client_row[0], str) else client_row[0]
            except (json.JSONDecodeError, TypeError):
                return False
            if not isinstance(cfg_data, dict) or cfg_data.get("sub_token") != token:
                return False
            if client_row[1] is not None and int(client_row[1]) > 0:
                owner_row = await (await d.execute(
                    "SELECT access_type, blocked_at, subscription_expires_at, sub_token "
                    "FROM tg_users WHERE tg_id=?",
                    (int(client_row[1]),),
                )).fetchone()
                if not owner_row:
                    return False
                if len(owner_row) > 3 and owner_row[3] and owner_row[3] != token:
                    return False
                return bool(_subscription_is_active(owner_row[0], owner_row[1], owner_row[2]))
            return True

    @app.get("/sub/token/{token}/add")
    async def add_happ_subscription(token: str, r: Request):
        """Показывает launcher с прямой ссылкой Happ для явного нажатия."""
        if _is_clash_subscription_client(r) or _has_explicit_vpn_client_signal(r) or r.query_params.get("format"):
            return await subscription_by_token(token, r)
        if not await _token_is_valid_for_happ_launcher(token):
            return StarletteResponse(
                b"# Invalid token",
                status_code=404,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        subscription_url = _subscription_url_for_request(r, token, fmt="")
        try:
            deep_link = await _create_happ_deep_link(subscription_url)
        except Exception as exc:
            logger.warning("[HAPP ADD] Could not create deep link: %s", exc)
            deep_link = ""
        copy_url = subscription_url
        return templates.TemplateResponse(r, "happ_install.html", {
            "add_url": deep_link,
            "subscription_url": subscription_url,
            "copy_url": copy_url,
            "auto_open": r.query_params.get("auto_open") == "1",
        }, headers={"Cache-Control": "no-store"})
    @app.get("/sub/token/{token}")
    async def subscription_by_token(token: str, r: Request):
        """
        Безопасный endpoint подписки. Ищет пользователя по sub_token (не по tg_id).
        Также поддерживает токены multi-клиентов, созданных через админку.
        Токен — рандомная строка 43 символа (secrets.token_urlsafe(32)).

        Форматы те же: ?format=singbox|hysteria|text
        """
        probe_token = probe_subscription_token()
        if probe_token and hmac.compare_digest(token, probe_token):
            fmt = r.query_params.get("format", "text")
            if fmt not in {"text", "hysteria"}:
                return StarletteResponse(
                    b"# External probe supports text format only",
                    status_code=400,
                    media_type="text/plain",
                )
            async with db.connect() as d:
                profiles = await protocols.get_profiles(
                    d, protocol="hysteria2", force_refresh=True
                )
                if not profiles:
                    return StarletteResponse(
                        b"# No profiles available",
                        status_code=503,
                        media_type="text/plain",
                    )
                server_host = (
                    await _active_server_host_for_connection(getattr(d, "conn", None))
                    or settings.server_url.replace("https://", "")
                )
                uris = protocols.generate_happ_country_uris(
                    "external_probe", server_host, profiles, probe_token
                )
                if fmt == "text":
                    try:
                        uris.extend(_external_probe_tuic_uris())
                    except ValueError:
                        return StarletteResponse(
                            b"# External probe TUIC profile is unavailable",
                            status_code=503,
                            media_type="text/plain; charset=utf-8",
                            headers={"Cache-Control": "no-store"},
                        )
                    uris.extend(_external_probe_anytls_uris())
            if not uris:
                return StarletteResponse(
                    b"# No URIs generated",
                    status_code=503,
                    media_type="text/plain",
                )
            return StarletteResponse(
                content="\n".join(uris),
                status_code=200,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )

        fmt = r.query_params.get("format")
        if fmt != "openflux" and _is_browser_request(r):
            if not await _token_is_valid_for_happ_launcher(token):
                return StarletteResponse(
                    b"# Invalid token",
                    status_code=404,
                    media_type="text/plain; charset=utf-8",
                    headers={"Cache-Control": "no-store"},
                )
            subscription_url = _subscription_url_for_request(r, token, fmt="")
            try:
                deep_link = await _create_happ_deep_link(subscription_url)
            except Exception as exc:
                logger.warning("[HAPP PAGE] Could not create deep link: %s", exc)
                deep_link = ""
            copy_url = subscription_url
            return templates.TemplateResponse(r, "happ_install.html", {
                "add_url": deep_link,
                "subscription_url": subscription_url,
                "copy_url": copy_url,
                "auto_open": False,
            }, headers={"Cache-Control": "no-store"})
        if fmt != "openflux" and not _is_vpn_subscription_client(r):
            mark_vpn_outcome(r, "non_client_blocked")
            return StarletteResponse(
                "Откройте эту ссылку в приложении Happ",
                status_code=403,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
            )
        raw_fmt = (fmt or "").strip().lower()
        if raw_fmt in ("clash", "mihomo"):
            fmt = "clash"
        elif raw_fmt in ("", "hysteria") and _is_clash_subscription_client(r):
            fmt = "clash"
        else:
            fmt = raw_fmt or "hysteria"

        if fmt == "openflux":
            from app.openflux import subscription as openflux_subscription
            return await openflux_subscription(token, r)

        async with db.connect() as d:
            # Ищем пользователя по токену в tg_users
            user_row = await (await d.execute(
                "SELECT tg_id, access_type, blocked_at, subscription_expires_at, "
                "subscription_device_limit, subscription_tariff_code, "
                "subscription_unlimited_devices, subscription_bonus_devices "
                "FROM tg_users WHERE sub_token=?", (token,)
            )).fetchone()

            tg_id = None

            if user_row:
                tg_id = user_row[0]

                async def finalize_app_response(response):
                    if is_app_device_request(r):
                        app_error = await authorize_app_device(d, tg_id, r)
                        if app_error is not None:
                            return app_error
                    return response

                if await _happ_device_is_blocked(d, tg_id, r):
                    if is_app_device_request(r):
                        return JSONResponse({'error': 'device_blocked'}, status_code=403,
                                            headers={'Cache-Control': 'no-store', 'X-Deytt-Device-Blocked': '1'})
                    return _blocked_happ_device_response(fmt)
                blocked_at = user_row[2]  # blocked_at timestamp
                subscription_expires_at = user_row[3]
                tariff_code = user_row[5] if len(user_row) > 5 else None
                device_limit = resolve_effective_device_limit({
                    "subscription_device_limit": user_row[4] if len(user_row) > 4 else None,
                    "subscription_tariff_code": tariff_code,
                    "subscription_unlimited_devices": bool(user_row[6]) if len(user_row) > 6 else False,
                    "subscription_expires_at": subscription_expires_at,
                    "subscription_bonus_devices": user_row[7] if len(user_row) > 7 else 0,
                })
                device_allowed = True
                if is_app_device_request(r):
                    if (str(tariff_code or "").startswith(("proxy_only", "custom_0_"))
                            or not _subscription_is_active(user_row[1], blocked_at, subscription_expires_at)):
                        return JSONResponse({"error": "subscription_inactive"}, status_code=403,
                                            headers={"Cache-Control": "no-store"})
                    # Validate the owner session and any existing slot before doing
                    # work, but only claim a free slot after a usable profile exists.
                    app_error = await authorize_app_device(d, tg_id, r, claim=False)
                    if app_error is not None:
                        return app_error
                    await _record_happ_device(d, tg_id, r)
                elif device_limit is None:
                    await _record_happ_device(d, tg_id, r)
                else:
                    async with d.transaction():
                        device_allowed = await _happ_device_is_allowed(d, tg_id, r, device_limit)
                        if device_allowed:
                            await _record_happ_device(d, tg_id, r)
                if not device_allowed:
                    mark_vpn_outcome(r, "device_limit")
                    limit_userinfo = _happ_userinfo(_subscription_expire_ts(subscription_expires_at))
                    limit_user_row = await (await d.execute(
                        "SELECT username FROM tg_users WHERE tg_id=?", (tg_id,)
                    )).fetchone()
                    limit_user_label = (
                        f"@{limit_user_row[0]}"
                        if limit_user_row and limit_user_row[0] else "@user"
                    )
                    limit_title = _happ_profile_title(limit_user_label)
                    limit_device_row = await (await d.execute(
                        "SELECT COUNT(*) FROM happ_devices WHERE tg_id=? AND blocked_at IS NULL", (tg_id,)
                    )).fetchone()
                    limit_announcement = _happ_subscription_announcement(
                        tariff_code,
                        int(limit_device_row[0] or 0) if limit_device_row else 0,
                        device_limit,
                    )
                    limit_headers = _happ_headers(
                        limit_title, limit_userinfo, announcement=limit_announcement
                    )
                    limit_body = _happ_body_preamble(
                        limit_title, limit_userinfo, limit_announcement
                    )
                    limit_body.append(_happ_device_limit_uri())
                    if fmt == "singbox":
                        return StarletteResponse(content=json.dumps({
                            "log": {"level": "info"}, "inbounds": [],
                            "outbounds": [{"type": "direct", "tag": "direct"}],
                            "route": {"rules": []},
                        }), status_code=200, media_type="application/json; charset=utf-8",
                            headers={**limit_headers, "Content-Type": "application/json; charset=utf-8"})
                    if fmt == "clash":
                        return StarletteResponse(
                            content=protocols.generate_clash_empty_subscription("⚠️ лимит устройств исчерпан"),
                            status_code=200,
                            media_type="text/yaml; charset=utf-8",
                            headers=_clash_headers(limit_title, limit_userinfo, limit_announcement),
                        )
                    return StarletteResponse(content="\n".join(limit_body), status_code=200,
                        media_type="text/plain; charset=utf-8", headers=limit_headers)

                # Happ uses the account token and paid entitlement. AWG client
                # rows may all be revoked when its independent quota runs out.
                if (str(tariff_code or "").startswith("proxy_only")
                        or str(tariff_code or "").startswith("custom_0_")
                        or not _subscription_is_active(user_row[1], blocked_at, subscription_expires_at)):
                    # Возвращаем "истекшую" подписку — Happ покажет "ключ истёк"
                    # HTTP-заголовки кодируются в latin-1, поэтому Profile-Title должен быть ASCII
                    mark_vpn_outcome(r, "subscription_inactive")
                    expired_title = "❌ ключ истёк"
                    expired_title_ascii = "Key expired"
                    expired_userinfo = "upload=0; download=0; total=0; expire=0"
                    expired_headers = _happ_headers(expired_title_ascii, expired_userinfo)

                    if fmt == "singbox":
                        # Пустой singbox конфиг с заголовком "истёк"
                        import json as json_module
                        expired_config = {
                            "log": {"level": "info"},
                            "inbounds": [],
                            "outbounds": [{"type": "direct", "tag": "direct"}],
                            "route": {"rules": []}
                        }
                        return StarletteResponse(
                            content=json_module.dumps(expired_config, indent=2),
                            status_code=200,
                            media_type="application/json; charset=utf-8",
                            headers={**expired_headers, "Content-Type": "application/json; charset=utf-8"}
                        )
                    elif fmt == "clash":
                        return StarletteResponse(
                            content=protocols.generate_clash_empty_subscription("❌ ключ истёк"),
                            status_code=200,
                            media_type="text/yaml; charset=utf-8",
                            headers=_clash_headers(expired_title, expired_userinfo),
                        )
                    else:
                        # Для hysteria/text/singbox — пустой список серверов с заголовком
                        expired_lines = _happ_body_preamble(expired_title, expired_userinfo)
                        expired_content = "\n".join(expired_lines + ["# ключ истёк. откройте telegram-канал для связи."])
                        return StarletteResponse(
                            content=expired_content,
                            status_code=200,
                            media_type="text/plain; charset=utf-8",
                            headers=expired_headers
                        )
            else:
                if is_app_device_request(r):
                    return JSONResponse({"error": "account_subscription_required"}, status_code=404,
                                        headers={"Cache-Control": "no-store"})
                # Fallback: ищем клиента (hysteria или multi) по sub_token в config JSON
                escaped_token = _escape_like(token)
                client_row = await (await d.execute(
                    "SELECT id, name, config, type, tg_id FROM clients WHERE is_active=1 AND config LIKE ? ESCAPE '\\'",
                    (f'%"{escaped_token}"%',)
                )).fetchone()

                if client_row:
                    try:
                        cfg_data = json.loads(client_row[2]) if isinstance(client_row[2], str) else client_row[2]
                        if cfg_data.get("sub_token") == token:
                            expire_ts = None
                            if client_row[4] is not None and client_row[4] > 0:
                                owner_tg_id = int(client_row[4])
                                owner_row = await (await d.execute(
                                    "SELECT access_type, blocked_at, subscription_expires_at, "
                                    "subscription_device_limit, subscription_tariff_code, "
                                    "subscription_unlimited_devices, sub_token, subscription_bonus_devices "
                                    "FROM tg_users WHERE tg_id=?",
                                    (owner_tg_id,),
                                )).fetchone()
                                if not owner_row:
                                    return StarletteResponse(
                                        b"# Invalid token", status_code=404, media_type="text/plain"
                                    )
                                owner_sub_token = owner_row[6] if len(owner_row) > 6 else None
                                if owner_sub_token and owner_sub_token != token:
                                    return StarletteResponse(
                                        b"# Invalid token", status_code=404, media_type="text/plain"
                                    )
                                if await _happ_device_is_blocked(d, owner_tg_id, r):
                                    return _blocked_happ_device_response(fmt)
                                owner_tariff = owner_row[4] if len(owner_row) > 4 else None
                                if (
                                    str(owner_tariff or "").startswith(("proxy_only", "custom_0_"))
                                    or not _subscription_is_active(owner_row[0], owner_row[1], owner_row[2])
                                ):
                                    mark_vpn_outcome(r, "subscription_inactive")
                                    if fmt == "clash":
                                        return StarletteResponse(
                                            content=protocols.generate_clash_empty_subscription("❌ ключ истёк"),
                                            status_code=200,
                                            media_type="text/yaml; charset=utf-8",
                                            headers=_clash_headers("❌ ключ истёк", _happ_userinfo(0)),
                                        )
                                    return StarletteResponse(
                                        b"# Subscription expired",
                                        status_code=200,
                                        media_type="text/plain",
                                        headers=_happ_headers("Key expired", _happ_userinfo(0)),
                                    )
                                owner_device_limit = resolve_effective_device_limit({
                                    "subscription_device_limit": owner_row[3] if len(owner_row) > 3 else None,
                                    "subscription_tariff_code": owner_tariff,
                                    "subscription_unlimited_devices": bool(owner_row[5]) if len(owner_row) > 5 else False,
                                    "subscription_expires_at": owner_row[2],
                                    "subscription_bonus_devices": owner_row[7] if len(owner_row) > 7 else 0,
                                })
                                if owner_device_limit is None:
                                    await _record_happ_device(d, owner_tg_id, r)
                                else:
                                    async with d.transaction():
                                        allowed = await _happ_device_is_allowed(
                                            d, owner_tg_id, r, owner_device_limit
                                        )
                                        if allowed:
                                            await _record_happ_device(d, owner_tg_id, r)
                                    if not allowed:
                                        mark_vpn_outcome(r, "device_limit")
                                        if fmt == "clash":
                                            return StarletteResponse(
                                                content=protocols.generate_clash_empty_subscription("⚠️ лимит устройств исчерпан"),
                                                status_code=200,
                                                media_type="text/yaml; charset=utf-8",
                                                headers=_clash_headers(
                                                    _happ_profile_title("@user"),
                                                    _happ_userinfo(_subscription_expire_ts(owner_row[2])),
                                                ),
                                            )
                                        return StarletteResponse(
                                            content=_happ_device_limit_uri(),
                                            status_code=200,
                                            media_type="text/plain; charset=utf-8",
                                            headers=_happ_headers(
                                                _happ_profile_title("@user"),
                                                _happ_userinfo(_subscription_expire_ts(owner_row[2])),
                                            ),
                                        )
                                expire_ts = _subscription_expire_ts(owner_row[2])
                            # Генерируем Hysteria URI для этого клиента
                            profiles = await protocols.get_profiles(d, protocol="hysteria2", force_refresh=True)

                            if not profiles:
                                return StarletteResponse(b"# No profiles available", status_code=404, media_type="text/plain")

                            client_name = client_row[1] or "client"
                            server_host = (
                                await _active_server_host_for_connection(getattr(d, "conn", None))
                                or settings.server_url.replace('https://', '')
                            )
                            uris = protocols.generate_happ_country_uris(
                                f"admin_{client_name}", server_host, profiles, token,
                            )

                            if not uris:
                                return StarletteResponse(b"# No URIs generated", status_code=500, media_type="text/plain")
                            userinfo = await _happ_userinfo_for_clients(
                                expire_ts,
                                {int(client_row[0])},
                                conn=getattr(d, "conn", None),
                            )

                            admin_title = _happ_profile_title("@admin")
                            # Генерируем профиль маршрутизации для Happ/Hiddify
                            routing_profile = protocols.generate_happ_routing_profile()
                            common_headers = _happ_headers(admin_title, userinfo, routing_profile)

                            if client_row[4] is not None and client_row[4] > 0:
                                owner_access = owner_row[0] if owner_row else None
                                fallback_lte_usage = await lte_monthly_usage(
                                    int(client_row[4]), conn=getattr(d, "conn", None)
                                )
                                apply_lte_profile(
                                    int(client_row[4]), token, uris,
                                    monthly_usage_bytes=fallback_lte_usage or 0,
                                    access_type=owner_access,
                                )

                            if fmt == "hysteria":
                                # Чистые URI для Happ/Hiddify (не base64!)
                                # Профиль маршрутизации передаётся через HTTP-заголовок routing
                                lines = _happ_body_preamble(admin_title, userinfo) + uris
                                return StarletteResponse(content="\n".join(lines), status_code=200, media_type="text/plain; charset=utf-8", headers=common_headers)
                            elif fmt == "clash":
                                clash_yaml = protocols.generate_clash_subscription(uris)
                                if not clash_yaml:
                                    return StarletteResponse(b"# No Clash proxies generated", status_code=500, media_type="text/plain")
                                return StarletteResponse(
                                    content=clash_yaml,
                                    status_code=200,
                                    media_type="text/yaml; charset=utf-8",
                                    headers=_clash_headers(admin_title, userinfo),
                                )
                            elif fmt == "singbox":
                                return StarletteResponse(
                                    b"# singbox format is not supported for Hysteria subscription tokens",
                                    status_code=400,
                                    media_type="text/plain",
                                    headers=common_headers,
                                )
                            elif fmt == "text":
                                lines = _happ_body_preamble(admin_title, userinfo) + uris
                                return StarletteResponse(content="\n".join(lines), status_code=200, media_type="text/plain; charset=utf-8", headers=common_headers)
                            else:
                                # По умолчанию — простые URI (совместимость с Happ)
                                lines = _happ_body_preamble(admin_title, userinfo) + uris
                                return StarletteResponse(content="\n".join(lines), status_code=200, media_type="text/plain; charset=utf-8", headers=common_headers)
                    except (json.JSONDecodeError, TypeError):
                        pass

                return StarletteResponse(b"# Invalid token", status_code=404, media_type="text/plain")

            # Срок берётся только из серверной записи пользователя.
            expire_ts = _subscription_expire_ts(subscription_expires_at)
            user_client_rows = await (await d.execute(
                "SELECT id FROM clients WHERE tg_id=? AND is_active=1",
                (tg_id,),
            )).fetchall()
            tg_user_row = await (await d.execute(
                "SELECT username FROM tg_users WHERE tg_id=?", (tg_id,)
            )).fetchone()
            user_stats_ids = {int(row[0]) for row in user_client_rows}
            access_type = user_row[1]
            lte_limit = lte_monthly_limit(access_type)
            device_row = await (await d.execute(
                "SELECT COUNT(*) FROM happ_devices WHERE tg_id=? AND blocked_at IS NULL", (tg_id,)
            )).fetchone()
            lte_usage_bytes = await lte_monthly_usage(
                tg_id, conn=getattr(d, "conn", None)
            )
            announcement = _happ_subscription_announcement(
                tariff_code,
                int(device_row[0] or 0) if device_row else 0,
                device_limit,
                cdn_usage_bytes=lte_usage_bytes,
                cdn_limit_bytes=lte_limit,
            )
            userinfo = await _happ_userinfo_for_clients(
                expire_ts,
                user_stats_ids,
                conn=getattr(d, "conn", None),
            )

            user_label = f"@{tg_user_row[0]}" if tg_user_row and tg_user_row[0] else "@user"
            profile_title = _happ_profile_title(user_label)

            # Генерируем профиль маршрутизации для Happ/Hiddify
            # Это настраивает DNS через прокси и правила маршрутизации (Telegram → VPN)
            routing_profile = protocols.generate_happ_routing_profile()

            common_headers = _happ_headers(
                profile_title, userinfo, routing_profile, announcement
            )

            # === SINGBOX FORMAT (default) ===
            if fmt == "singbox":
                user_agent = r.headers.get("user-agent", "").lower()
                client_header = r.headers.get("x-deytt-client", "").lower()
                is_connect_client = (
                    user_agent.startswith("deytt-connect/")
                    or client_header.startswith("deytt-connect")
                )
                disabled_xray_vers = {
                    v.strip().lower()
                    for v in os.environ.get("ANDROID_XRAY_ROUTES_DISABLED_VERSIONS", "").split(",")
                    if v.strip()
                }
                ua_ver = user_agent.removeprefix("deytt-connect/").split("/", 1)[0].split(" ", 1)[0].strip()
                xray_routes = (
                    is_connect_client
                    and r.query_params.get("route_engines") == "xray-v1"
                    and ua_ver not in disabled_xray_vers
                )
                singbox_config = await protocols.generate_singbox_subscription(tg_id, d, xray_routes=xray_routes)
                _inject_trial_de2_singbox(tg_id, singbox_config)

                if not singbox_config:
                    return JSONResponse(
                        {"error": "subscription_unavailable"},
                        status_code=503,
                        headers={"Cache-Control": "no-store", "Retry-After": "5"},
                    )

                add_personal_anytls(tg_id, singbox_config, is_connect=is_connect_client)
                add_l3ap_routes(singbox_config, is_connect=is_connect_client)
                attach_route_hops(singbox_config)
                import json as json_module
                content = json_module.dumps(singbox_config, indent=2, ensure_ascii=False)
                subscription_headers = {
                    **common_headers,
                    "Content-Type": "application/json; charset=utf-8",
                    "Content-Disposition": "inline; filename=deytt-vpn.json",
                }
                if (
                    is_connect_client
                    and (lte_usage_bytes or 0) < lte_limit
                    and any(
                        outbound.get("type") in ("urltest", "selector")
                        and "автоподбор" in outbound.get("tag", "").lower()
                        for outbound in singbox_config.get("outbounds", ())
                    )
                ):
                    subscription_headers["X-Deytt-Cdn-Lte"] = lte_xray_metadata(token)

                return await finalize_app_response(StarletteResponse(
                    content=content,
                    status_code=200,
                    media_type="application/json; charset=utf-8",
                    headers=subscription_headers,
                ))

            # === HYSTERIA / CLASH FORMAT ===
            # Возвращает чистые hy2:// URI для Happ/Hiddify или Mihomo YAML для FlClash/Clash.
            elif fmt in ("hysteria", "clash"):
                profiles = await protocols.get_profiles(d, protocol="hysteria2", force_refresh=True)

                if not profiles:
                    return StarletteResponse(b"# No profiles available", status_code=404, media_type="text/plain")

                server_host = (
                    await _active_server_host_for_connection(getattr(d, "conn", None))
                    or settings.server_url.replace('https://', '')
                )
                uris = protocols.generate_happ_country_uris(
                    f"deytt_{tg_id}", server_host, profiles, token,
                )

                if not uris:
                    return StarletteResponse(b"# No URIs generated", status_code=500, media_type="text/plain")

                apply_lte_profile(
                    tg_id, token, uris, monthly_usage_bytes=lte_usage_bytes or 0,
                    access_type=access_type,
                )
                _inject_trial_de2_happ(tg_id, uris)

                if fmt == "clash":
                    clash_yaml = protocols.generate_clash_subscription(uris)
                    if not clash_yaml:
                        return StarletteResponse(b"# No Clash proxies generated", status_code=500, media_type="text/plain")
                    response = StarletteResponse(
                        content=clash_yaml,
                        status_code=200,
                        media_type="text/yaml; charset=utf-8",
                        headers=_clash_headers(profile_title, userinfo, announcement),
                    )
                    return await finalize_app_response(response)

                # Профиль маршрутизации передаётся через HTTP-заголовок routing
                preamble = _happ_body_preamble(profile_title, userinfo, announcement)
                lines = preamble + uris
                response = StarletteResponse(
                    content="\n".join(lines),
                    status_code=200,
                    media_type="text/plain; charset=utf-8",
                    headers=common_headers,
                )
                return await finalize_app_response(response)

            # === TEXT FORMAT ===
            elif fmt == "text":
                profiles = await protocols.get_profiles(d, protocol="hysteria2", force_refresh=True)

                server_host = (
                    await _active_server_host_for_connection(getattr(d, "conn", None))
                    or settings.server_url.replace('https://', '')
                )
                uris = protocols.generate_happ_country_uris(
                    f"deytt_{tg_id}", server_host, profiles, token,
                )

                preamble = _happ_body_preamble(profile_title, userinfo, announcement)
                apply_lte_profile(
                    tg_id, token, uris, monthly_usage_bytes=lte_usage_bytes or 0,
                    access_type=access_type,
                )
                _inject_trial_de2_happ(tg_id, uris)
                lines = preamble + uris
                content = "\n".join(lines)

                response = StarletteResponse(
                    content=content,
                    status_code=200,
                    media_type="text/plain; charset=utf-8",
                    headers=common_headers,
                )
                return await finalize_app_response(response)

            # === AMNEZIAWG FORMAT (.conf file) ===
            elif fmt in ("amneziawg", "amneziawg31"):
                version = "31" if fmt == "amneziawg31" else "15"
                state = await _load_amnezia_config(token, version=version)
                if state.get("status") != "ready":
                    return StarletteResponse(
                        b"# No AmneziaWG config found. Activate family subscription first.",
                        status_code=404,
                        media_type="text/plain"
                    )
                configs = _amnezia_configs(state)
                server_id = str(r.query_params.get("server_id") or "").strip().lower()
                try:
                    if server_id:
                        selected_index, selected = _select_amnezia_server(
                            configs, server_id=server_id, version=version,
                        )
                    else:
                        selected_index, selected = 0, configs[0]
                except (IndexError, LookupError):
                    return StarletteResponse(
                        b"# AmneziaWG server not found",
                        status_code=404,
                        media_type="text/plain",
                    )
                servers = _amnezia_server_manifest(configs, version)
                selected_meta = _amnezia_server_meta(selected, selected_index, version)
                return await finalize_app_response(StarletteResponse(
                    content=selected["config"],
                    status_code=200,
                    media_type="text/plain; charset=utf-8",
                    headers={
                        **common_headers,
                        "Content-Disposition": (
                            f"inline; filename=deytt-{version}-{selected_meta['id']}.conf"
                        ),
                        "X-Deytt-Awg-Servers": json.dumps(servers, ensure_ascii=True),
                    }
                ))

            else:
                return StarletteResponse(
                    b"# Unknown format. Use: singbox, hysteria, clash, amneziawg, amneziawg31, text",
                    status_code=400,
                    media_type="text/plain"
                )
