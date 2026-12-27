"""VLESS: tcp(+tls), reality и автоподбор транспорта."""

from app.protocols_shared import (
    Optional,
    VLESS_TLS_FINGERPRINT,
    WS_TLS_FINGERPRINT,
    logger,
    settings,
    urllib,
    uuid,
)

# Допустимые транспорты строки «🇪🇺 автоподбор» (AUTO_PICK_TRANSPORT).
AUTO_PICK_TRANSPORTS = frozenset({"ws", "xhttp", "reality", "tcp_tls"})


class VlessMixin:
    def generate_vless(self, name: str, server_host: str, sub_token: str,
                       *, endpoint_host: Optional[str] = None,
                       sni_host: Optional[str] = None,
                       transport: Optional[str] = None,
                       ws_path: Optional[str] = None,
                       xhttp_mode: str = "auto",
                       port: int = 443) -> str:
        """Генерирует VLESS URI через устойчивый WS или legacy XHTTP.

        UUID клиента детерминированно выводится из sub_token через uuid5,
        поэтому миграция данных не требуется — все существующие пользователи
        получают VLESS автоматически при следующем запросе подписки.

        Args:
            name: Отображаемое имя (fragment после #)
            sub_token: Токен подписки пользователя (tg_users.sub_token)

        Returns:
            vless:// URI строка, или пустая строка при ошибке
        """
        try:
            if not settings.vless_uuid_namespace:
                logger.error("[VLESS ERR] vless_uuid_namespace не задан в конфигурации")
                return ""

            namespace = uuid.UUID(settings.vless_uuid_namespace)
            client_uuid = uuid.uuid5(namespace, sub_token)

            # XHTTP может работать на отдельном сервере, независимо от Hysteria2.
            # Пустое значение сохраняет прежнее поведение через общий VPN endpoint.
            srv_host = (
                endpoint_host
                or settings.vless_endpoint_host
                or settings.vpn_endpoint_host
                or server_host
            ).strip()
            sni = (sni_host or srv_host).strip()

            if not srv_host or not sni:
                logger.error("[VLESS ERR] endpoint or SNI is not configured")
                return ""

            encoded_name = urllib.parse.quote(name, safe="/")
            selected = (transport or settings.vless_transport or "ws").strip().lower()
            if selected == "ws":
                query = urllib.parse.urlencode({
                    "type": "ws",
                    "security": "tls",
                    "encryption": "none",
                    "sni": sni,
                    "host": sni,
                    "alpn": "http/1.1",
                    "fp": WS_TLS_FINGERPRINT,
                    "path": ws_path or settings.vless_ws_path,
                })
            elif selected == "xhttp":
                query = urllib.parse.urlencode({
                    "type": "xhttp",
                    "security": "tls",
                    "encryption": "none",
                    "sni": sni,
                    "host": sni,
                    "alpn": "h2",
                    "fp": VLESS_TLS_FINGERPRINT,
                    "path": settings.vless_xhttp_path,
                    "mode": xhttp_mode,
                })
            else:
                logger.error("[VLESS ERR] unsupported transport: %s", selected)
                return ""
            return f"vless://{client_uuid}@{srv_host}:{port}?{query}#{encoded_name}"
        except Exception as e:
            logger.error("[VLESS ERR] %s", e)
            return ""
    def generate_vless_regional_reality(self, name: str, sub_token: str,
                                        *, edge_host: str, port: int = 443) -> str:
        """Региональная VLESS+TCP+REALITY ссылка для edge-узла.

        TCP уходит на адрес узла, SNI — общий self-SNI флота
        (auto_pick_reality_sni): ключи и serverNames у всех узлов флота одни,
        поэтому узлу достаточно маршрута этого SNI на свой loopback :9444.
        Trojan при этом живёт на отдельных tr-* доменах и не задевается.
        """
        try:
            if not settings.auto_pick_reality_configured:
                logger.error("[VLESS REGIONAL REALITY ERR] reality is not configured")
                return ""
            edge_host = (edge_host or "").strip()
            if not edge_host or not settings.vless_uuid_namespace:
                logger.error("[VLESS REGIONAL REALITY ERR] edge host or uuid namespace missing")
                return ""
            namespace = uuid.UUID(settings.vless_uuid_namespace)
            client_uuid = uuid.uuid5(namespace, sub_token)
            sni = settings.auto_pick_reality_sni.strip()
            query = urllib.parse.urlencode({
                "type": "tcp",
                "security": "reality",
                "encryption": "none",
                "sni": sni,
                "fp": VLESS_TLS_FINGERPRINT,
                "pbk": settings.auto_pick_reality_public_key.strip(),
                "sid": settings.auto_pick_reality_short_id.strip(),
                **({"flow": settings.auto_pick_reality_flow.strip()}
                   if settings.auto_pick_reality_flow.strip() else {}),
            })
            encoded_name = urllib.parse.quote(name, safe="")
            return f"vless://{client_uuid}@{edge_host}:{port}?{query}#{encoded_name}"
        except (TypeError, ValueError) as exc:
            logger.error("[VLESS REGIONAL REALITY ERR] %s", exc)
            return ""
    def generate_vless_tcp_tls(self, name: str, server_host: str, sub_token: str,
                               *, endpoint_host: Optional[str] = None) -> str:
        """Generate a VLESS+TCP+TLS URI for the Happ auto-pick endpoint."""
        try:
            if not settings.vless_uuid_namespace:
                logger.error("[VLESS TCP+TLS ERR] UUID namespace is not configured")
                return ""

            namespace = uuid.UUID(settings.vless_uuid_namespace)
            client_uuid = uuid.uuid5(namespace, sub_token)
            srv_host = (
                endpoint_host
                or settings.vless_tcp_tls_endpoint_host
                or settings.happ_auto_pick_host
                or settings.vpn_endpoint_host
                or server_host
            )
            port = int(settings.vless_tcp_tls_port)
            if not srv_host or not 1 <= port <= 65535:
                logger.error("[VLESS TCP+TLS ERR] endpoint or port is invalid")
                return ""

            sni = settings.vless_tcp_tls_sni or srv_host
            reality_flow = (settings.vless_tcp_tls_flow or "xtls-rprx-vision").strip()
            query = urllib.parse.urlencode({
                "type": "tcp",
                "security": "tls",
                "encryption": "none",
                "sni": sni,
                "fp": VLESS_TLS_FINGERPRINT,
                **({"flow": reality_flow} if reality_flow else {}),
            })
            encoded_name = urllib.parse.quote(name, safe="")
            return f"vless://{client_uuid}@{srv_host}:{port}?{query}#{encoded_name}"
        except (TypeError, ValueError) as exc:
            logger.error("[VLESS TCP+TLS ERR] %s", exc)
            return ""
    def generate_vless_reality(self, name: str, server_host: str, sub_token: str,
                               *, endpoint_host: Optional[str] = None) -> str:
        """Generate a VLESS+TCP+REALITY URI for the Happ auto-pick endpoint.

        Тот же сырой TCP без HTTP-обёртки, что и TCP+TLS, но handshake выдаёт
        нормальный TLS маскируемого сайта: сырой TLS на 443/9443 провайдер
        добивает после handshake, и туннель показывает зелёный пинг без трафика.
        """
        try:
            if not settings.vless_uuid_namespace:
                logger.error("[VLESS REALITY ERR] UUID namespace is not configured")
                return ""
            if not settings.auto_pick_reality_configured:
                logger.error(
                    "[VLESS REALITY ERR] mask, key pair or short ID is not configured"
                )
                return ""

            namespace = uuid.UUID(settings.vless_uuid_namespace)
            client_uuid = uuid.uuid5(namespace, sub_token)
            srv_host = (
                endpoint_host
                or settings.vless_tcp_tls_endpoint_host
                or settings.happ_auto_pick_host
                or settings.vpn_endpoint_host
                or server_host
            )
            port = int(settings.auto_pick_public_port)
            if not srv_host or not 1 <= port <= 65535:
                logger.error("[VLESS REALITY ERR] endpoint or port is invalid")
                return ""

            reality_flow = settings.auto_pick_reality_flow.strip()
            query = urllib.parse.urlencode({
                "type": "tcp",
                "security": "reality",
                "encryption": "none",
                "pbk": settings.auto_pick_reality_public_key.strip(),
                "sni": settings.auto_pick_reality_sni.strip(),
                "fp": VLESS_TLS_FINGERPRINT,
                "sid": settings.auto_pick_reality_short_id.strip(),
                **({"flow": reality_flow} if reality_flow else {}),
            })
            encoded_name = urllib.parse.quote(name, safe="")
            return f"vless://{client_uuid}@{srv_host}:{port}?{query}#{encoded_name}"
        except (TypeError, ValueError) as exc:
            logger.error("[VLESS REALITY ERR] %s", exc)
            return ""
