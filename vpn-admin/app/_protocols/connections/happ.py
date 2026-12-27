"""Happ URIs: раскладка по регионам, edge-узлы, obfs."""

from app.protocols_shared import (
    Any,
    Dict,
    List,
    json,
    logger,
    registered_happ_nodes,
    settings,
)

from .hysteria import HysteriaMixin
from .multi import MultiMixin
from .vless import AUTO_PICK_TRANSPORTS


REGIONAL_VLESS_TRANSPORTS = {"ws", "xhttp", "reality"}
HAPP_COUNTRY_ORDER = ("de", "fi", "us", "ca", "pl", "it", "ru")
HAPP_REQUIRED_EDGES = frozenset(HAPP_COUNTRY_ORDER) - {"pl", "us", "ca"}


class HappMixin:
    @staticmethod
    def _regional_ws_path(region: Dict[str, Any], protocol: str) -> str:
        """Reject malformed relay paths instead of publishing a different route."""
        field = f"{protocol}_ws_path"
        path = str(region.get(field) or "")
        if path and (
            not path.startswith("/") or path.startswith("//")
            or any(char.isspace() for char in path)
        ):
            raise ValueError(f"{field} must be an absolute path without whitespace")
        if path and protocol == "vless" and str(
            region.get("vless_transport") or settings.vless_transport
        ).strip().lower() != "ws":
            raise ValueError("vless_ws_path requires ws transport")
        return path

    @staticmethod
    def _vless_transport_label(transport: str) -> str:
        """Return a stable visible transport revision for Happ node identity."""
        return (transport or "xhttp").strip().lower().replace("_", "-")

    @classmethod
    def _auto_pick_profile_name(cls, transport: str) -> str:
        return f"🇪🇺 автоподбор • {cls._vless_transport_label(transport)}"

    @classmethod
    def _regional_vless_profile_name(cls, label: str, transport: str = "") -> str:
        flag, sep, code = label.partition(" ")
        code_part = code if sep else label
        code_part = "usa" if code_part == "us" else code_part
        flag_part = f"{flag} " if sep else ""
        transport_label = cls._vless_transport_label(transport)
        if code_part.lower() == "ru":
            return f"{flag_part}[⚡]  {code_part} • {transport_label} (speed)"
        return f"{flag_part}[🛰️]  {code_part} • {transport_label} (stable)"

    @classmethod
    def _regional_trojan_profile_name(cls, label: str) -> str:
        flag, sep, code = label.partition(" ")
        code_part = code if sep else label
        code_part = "usa" if code_part == "us" else code_part
        flag_part = f"{flag} " if sep else ""
        is_direct = (code_part.lower() == "ru")
        trojan_icon = "[⚡]" if is_direct else "[🛰️]"
        trojan_mode = "speed" if is_direct else "stable"
        return f"{flag_part}{trojan_icon}  {code_part} • trojan ({trojan_mode})"

    @staticmethod
    def _route_port(value: Any, field: str) -> int:
        """Validate an optional public route port without accepting booleans."""
        if isinstance(value, bool):
            raise ValueError(f"{field} must be between 1 and 65535")
        if isinstance(value, int):
            port = value
        elif isinstance(value, str) and value.strip().isdigit():
            port = int(value.strip())
        else:
            raise ValueError(f"{field} must be between 1 and 65535") from None
        if not 1 <= port <= 65535:
            raise ValueError(f"{field} must be between 1 and 65535")
        return port

    @classmethod
    def _apply_subscription_route_overrides(
        cls, nodes: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Merge an optional non-secret endpoint map over existing regions."""
        raw = settings.subscription_route_overrides_json.strip()
        if not raw:
            return nodes
        try:
            overrides = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("SUBSCRIPTION_ROUTE_OVERRIDES_JSON must be valid JSON") from None
        if not isinstance(overrides, dict):
            raise ValueError("SUBSCRIPTION_ROUTE_OVERRIDES_JSON must be an object")

        allowed_fields = {
            "tcp_relay_host", "tcp_relay_port", "trojan_host",
            "hysteria_front_host", "hysteria_sni_host", "hysteria_port_overrides",
            "tuic_front_host", "tuic_front_port",
        }
        if set(overrides) - {"DE", "FI"}:
            raise ValueError("subscription route overrides support only DE and FI")

        normalized: Dict[str, Dict[str, Any]] = {}
        for raw_region, raw_fields in overrides.items():
            region = str(raw_region).upper()
            if not isinstance(raw_fields, dict):
                raise ValueError(f"{region} route override must be an object")
            unknown_fields = set(raw_fields) - allowed_fields
            if unknown_fields:
                raise ValueError(f"{region} route override contains unsupported fields")
            fields = dict(raw_fields)
            for field in (
                "tcp_relay_host", "trojan_host", "hysteria_front_host",
                "hysteria_sni_host", "tuic_front_host",
            ):
                if field in fields:
                    fields[field] = MultiMixin._require_tls_hostname(
                        field, str(fields[field]).strip(),
                    )
            for field in ("tcp_relay_port", "tuic_front_port"):
                if field in fields:
                    fields[field] = cls._route_port(fields[field], field)
            if bool(fields.get("tcp_relay_host")) != ("tcp_relay_port" in fields):
                raise ValueError(f"{region} TCP relay host and port must be configured together")
            if bool(fields.get("tuic_front_host")) != ("tuic_front_port" in fields):
                raise ValueError(f"{region} TUIC front host and port must be configured together")
            if "hysteria_port_overrides" in fields:
                port_overrides = fields["hysteria_port_overrides"]
                if not isinstance(port_overrides, dict):
                    raise ValueError("hysteria_port_overrides must be an object")
                if any(not isinstance(value, str) for value in port_overrides.values()):
                    raise ValueError("hysteria_port_overrides values must be strings")
                fields["hysteria_port_overrides"] = {
                    str(key): HysteriaMixin._validate_hysteria_port_spec(value)
                    for key, value in port_overrides.items()
                }
            if (
                "hysteria_front_host" in fields
                and str(settings.happ_hysteria_profile) not in fields.get(
                    "hysteria_port_overrides", {}
                )
            ):
                raise ValueError(
                    f"{region} Hysteria relay requires a port for the active Happ profile"
                )
            normalized[region] = fields

        by_region: Dict[str, List[int]] = {}
        for index, node in enumerate(nodes):
            label = HappMixin._short_region_label(str(node.get("label", "")))
            region = label.rsplit(" ", 1)[-1].upper()
            by_region.setdefault(region, []).append(index)
        for region in normalized:
            matches = by_region.get(region, [])
            if len(matches) != 1:
                raise ValueError(f"{region} route override requires one existing feed region")

        merged = []
        for node in nodes:
            region = HappMixin._short_region_label(
                str(node.get("label", "")),
            ).rsplit(" ", 1)[-1].upper()
            fields = normalized.get(region, {})
            if "hysteria_front_host" in fields and not (
                fields.get("hysteria_sni_host") or node.get("hysteria_sni_host")
            ):
                origin_sni = str(node.get("hysteria_host", "")).strip()
                if not origin_sni:
                    raise ValueError(f"{region} Hysteria relay requires an origin SNI")
                fields = {**fields, "hysteria_sni_host": origin_sni}
            merged.append({**node, **fields})
        return merged

    def generate_happ_country_uris(self, name: str, server_host: str,
                                   profiles: List[Dict], sub_token: str) -> List[str]:
        """Сформировать единственную поддерживаемую раскладку Happ."""
        edges = self._get_additional_edge_nodes()
        supported_edges: Dict[str, Dict[str, Any]] = {}
        unsupported_regions = set()
        duplicate_regions = set()
        for edge in edges:
            short_label = self._short_region_label(str(edge.get("label", "")))
            region_code = short_label.rsplit(" ", 1)[-1]
            if region_code == "pl" or region_code not in HAPP_COUNTRY_ORDER:
                unsupported_regions.add(region_code or "unknown")
                continue
            if region_code in supported_edges:
                duplicate_regions.add(region_code)
                continue
            supported_edges[region_code] = edge
        if unsupported_regions:
            logger.warning(
                "[HAPP LAYOUT] ignored unsupported edge regions: %s",
                ", ".join(sorted(unsupported_regions)),
            )
        edges = list(supported_edges.values())
        selected_profile = next(
            (
                profile for profile in profiles
                if str(profile.get("name", "")) == settings.happ_hysteria_profile
            ),
            None,
        )
        issues: List[str] = []
        if not settings.happ_auto_pick_host.strip():
            issues.append("HAPP_AUTO_PICK_HOST is empty")
        if not settings.trojan_endpoint_host.strip():
            issues.append("TROJAN_ENDPOINT_HOST is empty")
        if not settings.vless_uuid_namespace.strip():
            issues.append("VLESS_UUID_NAMESPACE is empty")
        if selected_profile is None:
            issues.append(
                f"HAPP_HYSTERIA_PROFILE={settings.happ_hysteria_profile!r} is not active"
            )
        if not edges:
            issues.append("no edge regions are configured")
        configured_regions = {
            self._short_region_label(str(edge.get("label", ""))).rsplit(" ", 1)[-1]
            for edge in edges
        }
        missing_regions = HAPP_REQUIRED_EDGES - configured_regions
        if missing_regions:
            issues.append(
                "missing required regions: " + ", ".join(sorted(missing_regions))
            )
        if duplicate_regions:
            issues.append(
                "duplicate required regions: " + ", ".join(sorted(duplicate_regions))
            )
        for edge in edges:
            label = self._short_region_label(edge["label"])
            if not edge.get("trojan_host"):
                issues.append(f"{label} has no Trojan")
            if label.rsplit(" ", 1)[-1] in settings.vless_xhttp_routes:
                continue
            regional_transport = str(
                edge.get("vless_transport", settings.vless_transport) or "xhttp"
            ).strip().lower()
            if regional_transport not in REGIONAL_VLESS_TRANSPORTS:
                issues.append(
                    f"{self._short_region_label(edge['label'])} has invalid "
                    f"VLESS transport {regional_transport!r}"
                )
            elif regional_transport == "reality" and not settings.auto_pick_reality_configured:
                issues.append(
                    f"{self._short_region_label(edge['label'])} selected VLESS reality "
                    "without mask, key pair and short ID"
                )
        primary_transport = (
            settings.vless_primary_transport or settings.vless_transport
        ).strip().lower()
        if primary_transport not in REGIONAL_VLESS_TRANSPORTS:
            issues.append(
                f"VLESS_PRIMARY_TRANSPORT={primary_transport!r} must be one of "
                + ", ".join(sorted(REGIONAL_VLESS_TRANSPORTS))
            )
        transport = "xhttp" if "auto" in settings.vless_xhttp_routes else (
            settings.auto_pick_transport or ""
        ).strip().lower()
        if transport not in AUTO_PICK_TRANSPORTS:
            issues.append(
                f"AUTO_PICK_TRANSPORT={settings.auto_pick_transport!r} must be one of "
                + ", ".join(sorted(AUTO_PICK_TRANSPORTS))
            )
        elif transport == "reality" and not settings.auto_pick_reality_configured:
            issues.append("REALITY auto-pick selected without mask, key pair and short ID")
        if issues:
            message = "; ".join(issues)
            logger.error("[HAPP LAYOUT] fixed layout unavailable: %s", message)
            raise ValueError(f"fixed Happ layout unavailable: {message}")

        candidate = self._generate_fixed_happ_uris(
            name, server_host, selected_profile, sub_token, edges,
        )
        expected_count = 1 + 3 * (1 + len(edges))
        if len(candidate) != expected_count:
            logger.error(
                "[HAPP LAYOUT] fixed layout generated %d of %d rows",
                len(candidate), expected_count,
            )
            raise RuntimeError(
                f"fixed Happ layout generated {len(candidate)} of {expected_count} rows"
            )
        return candidate
    def _generate_fixed_happ_uris(
        self, name: str, server_host: str, profile: Dict, sub_token: str,
        edges: List[Dict[str, Any]],
    ) -> List[str]:
        """Build auto-pick plus VLESS, Trojan, and one Hysteria node per region."""
        uris: List[str] = []

        auto_route = settings.vless_xhttp_routes.get("auto")
        transport = "xhttp" if auto_route else (settings.auto_pick_transport or "xhttp").strip().lower()
        auto_pick_name = self._auto_pick_profile_name(transport)
        if auto_route:
            auto_pick_host = auto_route.host
        elif transport in {"ws", "xhttp"}:
            # Prefer IPv4-only auto.deytt.space to avoid IPv6 AAAA timeouts on client networks.
            auto_pick_host = (
                settings.happ_auto_pick_host or settings.vpn_endpoint_host
            ).strip()
        else:
            auto_pick_host = (
                settings.vless_tcp_tls_endpoint_host or settings.happ_auto_pick_host
            ).strip()
        if auto_pick_host:
            # Один endpoint, три возможных транспорта. Обёрнутый XHTTP остаётся
            # дефолтом: сырые варианты (TLS и REALITY, с flow и без) устанавливают
            # соединение и пропускают пинг у клиента, но TCP-поток из TUN к ним не
            # доходит ни на 443, ни на 9443 — см. configuration notes, раздел Findings.
            auto_generators = {
                "ws": self.generate_vless,
                "xhttp": self.generate_vless,
                "tcp_tls": self.generate_vless_tcp_tls,
                "reality": self.generate_vless_reality,
            }
            if transport in {"ws", "xhttp"}:
                auto_uri = self.generate_vless(
                    auto_pick_name,
                    server_host,
                    sub_token,
                    endpoint_host=auto_pick_host,
                    sni_host=auto_route.sni if auto_route else (
                        settings.happ_auto_pick_host or auto_pick_host
                    ).strip(),
                    transport=transport,
                    xhttp_mode=auto_route.mode if auto_route else "auto",
                    port=auto_route.port if auto_route else 443,
                )
            else:
                auto_generator = auto_generators.get(transport, self.generate_vless)
                auto_uri = auto_generator(
                    auto_pick_name, server_host, sub_token,
                    endpoint_host=auto_pick_host,
                )
            if auto_uri:
                uris.append(auto_uri)

        primary_hysteria_front = settings.hysteria_primary_front_host.strip()
        primary_hysteria_sni = settings.hysteria_primary_sni_host.strip()
        if primary_hysteria_front and (
            not primary_hysteria_sni
            or primary_hysteria_sni.casefold() == primary_hysteria_front.casefold()
        ):
            raise ValueError(
                "HYSTERIA_PRIMARY_FRONT_HOST may only be a transparent relay "
                "that preserves the NL Hysteria TLS identity"
            )
        if primary_hysteria_front:
            primary_hysteria_front = self._require_tls_hostname(
                "hysteria_primary_front_host", primary_hysteria_front,
            )
        if primary_hysteria_sni:
            primary_hysteria_sni = self._require_tls_hostname(
                "hysteria_primary_sni_host", primary_hysteria_sni,
            )
        primary_hysteria_ports = {}
        if settings.hysteria_primary_port_override:
            primary_hysteria_ports[settings.happ_hysteria_profile] = (
                settings.hysteria_primary_port_override
            )

        regions = [{
            "label": self._short_region_label("🇵🇱"),
            # Hysteria is UDP and cannot use the proxied control-plane host.
            "hysteria_host": settings.hysteria_endpoint_host.strip() or settings.vpn_endpoint_host or server_host,
            "hysteria_front_host": primary_hysteria_front,
            "hysteria_sni_host": primary_hysteria_sni,
            "vless_host": (
                settings.trojan_endpoint_host.strip()
                or settings.vless_cdn_host.strip()
                or settings.vpn_endpoint_host
                or server_host
            ),
            "trojan_host": settings.trojan_endpoint_host.strip(),
            "vless_transport": (
                settings.vless_primary_transport or settings.vless_transport
            ),
            "vless_reality_port": settings.vless_primary_reality_port,
            "include_cert_pin": settings.hysteria_primary_include_cert_pin,
            "include_obfs": settings.hysteria_primary_include_obfs,
            "hysteria_port_overrides": primary_hysteria_ports,
        }, *edges]
        regions.sort(key=lambda region: HAPP_COUNTRY_ORDER.index(
            self._short_region_label(region["label"]).rsplit(" ", 1)[-1]
        ))

        for region in regions:
            label = self._short_region_label(region["label"])
            regional_transport = str(
                region.get("vless_transport", settings.vless_transport) or "xhttp"
            ).strip().lower()
            tcp_relay_host = str(region.get("tcp_relay_host", "")).strip()
            tcp_relay_port = int(region.get("tcp_relay_port") or 443)
            # A region may use a dedicated TCP relay while keeping its origin
            # hostname as the WS identity and its fleet SNI for Reality.
            vless_endpoint = tcp_relay_host or (
                str(region.get("vless_front_host", "")).strip()
                or region["vless_host"]
            )
            xhttp_route = settings.vless_xhttp_routes.get(label.rsplit(" ", 1)[-1])
            if xhttp_route:
                vless_uri = self.generate_vless(
                    self._regional_vless_profile_name(label, "xhttp"), server_host, sub_token,
                    endpoint_host=xhttp_route.host, sni_host=xhttp_route.sni,
                    port=xhttp_route.port, transport="xhttp", xhttp_mode=xhttp_route.mode,
                )
            elif regional_transport == "reality":
                vless_uri = self.generate_vless_regional_reality(
                    self._regional_vless_profile_name(label, regional_transport),
                    sub_token,
                    edge_host=vless_endpoint,
                    port=(
                        tcp_relay_port if tcp_relay_host
                        else region.get("vless_reality_port", 443)
                    ),
                )
            else:
                vless_uri = self.generate_vless(
                    self._regional_vless_profile_name(label, regional_transport),
                    server_host,
                    sub_token,
                    endpoint_host=vless_endpoint,
                    sni_host=(
                        str(region["vless_host"])
                        if tcp_relay_host else None
                    ),
                    transport=regional_transport,
                    port=tcp_relay_port if tcp_relay_host else 443,
                    ws_path=self._regional_ws_path(region, "vless"),
                )
            flag, sep, code = label.partition(" ")
            code_part = code if sep else label
            code_part = "usa" if code_part == "us" else code_part
            flag_part = f"{flag} " if sep else ""
            is_direct = (code_part.lower() == "ru")
            trojan_icon = "[⚡]" if is_direct else "[🛰️]"
            trojan_mode = "speed" if is_direct else "stable"
            trojan_origin = str(region["trojan_host"])
            trojan_uri = self.generate_trojan(
                self._regional_trojan_profile_name(label), sub_token,
                endpoint_host=tcp_relay_host or trojan_origin,
                sni_host=trojan_origin if tcp_relay_host else None,
                port=tcp_relay_port if tcp_relay_host else 443,
                ws_path=self._regional_ws_path(region, "trojan"),
            )
            hysteria_cascaded = (
                code_part.lower() != "ru"
                and bool(str(region.get("hysteria_front_host", "")).strip())
            )
            hysteria_icon = "[🛰️]" if hysteria_cascaded else "[⚡]"
            hysteria_mode = "stable" if hysteria_cascaded else "speed"
            hysteria_profile = {**profile, "display_name": f"• hysteria ({hysteria_mode})"}
            hysteria_endpoint = (
                str(region.get("hysteria_front_host", "")).strip()
                or region["hysteria_host"]
            )
            hysteria_sni = str(region.get("hysteria_sni_host", "")).strip()
            hysteria_uri, _, _ = self.generate_hysteria(
                name, server_host, hysteria_profile, password_override=sub_token,
                endpoint_host=hysteria_endpoint,
                sni_host=hysteria_sni or None,
                location_label=f"{flag_part}{hysteria_icon}  {code_part}",
                include_cert_pin=region["include_cert_pin"],
                include_obfs=region["include_obfs"],
                port_override=region["hysteria_port_overrides"].get(
                    str(profile.get("name", ""))
                ),
            )
            uris.extend(uri for uri in (vless_uri, trojan_uri, hysteria_uri) if uri)
        return uris
    @staticmethod
    def _get_edge_obfs_config(profiles: List[Dict]) -> Dict[str, str]:
        """Найти рабочие obfs-параметры профиля для edge-узлов."""
        for profile in profiles:
            config = profile.get("config", {})
            obfs = config.get("obfs")
            obfs_password = config.get("obfs_password")
            if isinstance(obfs, str) and isinstance(obfs_password, str) and obfs and obfs_password:
                return {"obfs": obfs, "obfs_password": obfs_password}
        return {}
    @staticmethod
    def _short_region_label(label: str) -> str:
        """Добавить к emoji-флагу короткий ISO-код страны строчными буквами."""
        clean_label = label.strip()
        regional_indicators = [
            char for char in clean_label
            if 0x1F1E6 <= ord(char) <= 0x1F1FF
        ]
        if len(regional_indicators) >= 2:
            code = "".join(
                chr(ord(char) - 0x1F1E6 + ord("a"))
                for char in regional_indicators[:2]
            )
            flag = "".join(regional_indicators[:2])
            return f"{flag} {code}"
        return clean_label.lower()
    @staticmethod
    def _get_additional_edge_nodes() -> List[Dict[str, Any]]:
        """Получить дополнительные регионы из JSON или runtime-реестра."""
        runtime_nodes: List[Dict[str, Any]] = []
        configured_nodes = None
        try:
            runtime_nodes = registered_happ_nodes()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.error("[EDGE NODES] runtime-реестр недоступен: %s", exc)

        if settings.edge_nodes_json:
            try:
                raw_nodes = json.loads(settings.edge_nodes_json)
                if not isinstance(raw_nodes, list):
                    raise ValueError("EDGE_NODES_JSON должен быть JSON-массивом")
                nodes = []
                for node in raw_nodes:
                    if not isinstance(node, dict):
                        raise ValueError("каждый edge-узел должен быть объектом")
                    label = str(node.get("label", "")).strip()
                    hysteria_host = str(node.get("hysteria_host", "")).strip()
                    hysteria_front_host = str(node.get("hysteria_front_host", "")).strip()
                    hysteria_sni_host = str(node.get("hysteria_sni_host", "")).strip()
                    vless_host = str(node.get("vless_host", hysteria_host)).strip()
                    vless_front_host = str(node.get("vless_front_host", "")).strip()
                    vless_transport = str(
                        node.get("vless_transport", settings.vless_transport)
                    ).strip().lower()
                    trojan_host = str(node.get("trojan_host", "")).strip()
                    port_overrides = node.get("hysteria_port_overrides") or {}
                    if not label or not hysteria_host or not vless_host:
                        raise ValueError("edge-узлу нужны label, hysteria_host и vless_host")
                    hysteria_host = MultiMixin._require_tls_hostname(
                        "hysteria_host", hysteria_host,
                    )
                    if hysteria_front_host:
                        hysteria_front_host = MultiMixin._require_tls_hostname(
                            "hysteria_front_host", hysteria_front_host,
                        )
                    if hysteria_sni_host:
                        hysteria_sni_host = MultiMixin._require_tls_hostname(
                            "hysteria_sni_host", hysteria_sni_host,
                        )
                    vless_host = MultiMixin._require_tls_hostname(
                        "vless_host", vless_host,
                    )
                    if vless_front_host:
                        vless_front_host = MultiMixin._require_tls_hostname(
                            "vless_front_host", vless_front_host,
                        )
                    if trojan_host:
                        trojan_host = MultiMixin._require_tls_hostname(
                            "trojan_host", trojan_host,
                        )
                    if not isinstance(port_overrides, dict):
                        raise ValueError("hysteria_port_overrides должен быть объектом")
                    nodes.append({
                        "label": label,
                        "hysteria_host": hysteria_host,
                        "hysteria_front_host": hysteria_front_host,
                        "hysteria_sni_host": hysteria_sni_host,
                        "vless_host": vless_host,
                        "vless_front_host": vless_front_host,
                        "vless_transport": vless_transport,
                        "vless_ws_path": node.get("vless_ws_path", ""),
                        "trojan_host": trojan_host,
                        "trojan_ws_path": node.get("trojan_ws_path", ""),
                        "chain_trojan_host": node.get("chain_trojan_host", ""),
                        "chain_trojan_path": node.get("chain_trojan_path", ""),
                        "include_cert_pin": bool(node.get("include_cert_pin", False)),
                        "include_obfs": (
                            settings.hysteria_edge_obfs_enabled
                            and bool(node.get("include_obfs", False))
                        ),
                        "hysteria_port_overrides": {
                            str(key): HysteriaMixin._validate_hysteria_port_spec(value)
                            for key, value in port_overrides.items()
                        },
                    })
                known_hosts = {node["hysteria_host"] for node in nodes}
                configured_nodes = nodes + [
                    node for node in runtime_nodes
                    if node["hysteria_host"] not in known_hosts
                ]
            except (TypeError, ValueError) as exc:
                logger.error("[EDGE NODES] некорректный EDGE_NODES_JSON: %s", exc)

        base_nodes = configured_nodes if configured_nodes is not None else runtime_nodes
        nodes = HappMixin._apply_subscription_route_overrides(base_nodes)
        relays = {"us.deytt.space": (18473, 18474), "ca.deytt.space": (18478, 18479)}
        for node in nodes:
            origin = node["hysteria_host"]
            if origin in relays:
                hy, tuic = relays[origin]
                node.update(hysteria_front_host="ru.deytt.space", hysteria_sni_host=origin,
                            hysteria_port_overrides={settings.happ_hysteria_profile: str(hy)},
                            tuic_front_host="ru.deytt.space", tuic_front_port=tuic)
        return nodes
