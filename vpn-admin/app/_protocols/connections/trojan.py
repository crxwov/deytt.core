"""Trojan: генерация URI."""

from app.protocols_shared import (
    Optional,
    WS_TLS_FINGERPRINT,
    logger,
    settings,
    urllib,
    uuid,
)


class TrojanMixin:
    def generate_trojan(
        self, name: str, sub_token: str, *, endpoint_host: str,
        sni_host: Optional[str] = None, port: int = 443,
        ws_path: Optional[str] = None,
    ) -> str:
        """Generate a deterministic Trojan+WebSocket URI for one regional endpoint."""
        try:
            if not settings.vless_uuid_namespace or not endpoint_host:
                logger.error("[TROJAN ERR] namespace or endpoint host is not configured")
                return ""

            namespace = uuid.UUID(settings.vless_uuid_namespace)
            password = uuid.uuid5(namespace, f"trojan:{sub_token}")
            server_name = (sni_host or endpoint_host).strip()
            query = urllib.parse.urlencode({
                "security": "tls",
                "type": "ws",
                "sni": server_name,
                "host": server_name,
                "path": ws_path or settings.trojan_ws_path,
                "alpn": "http/1.1",
                "fp": WS_TLS_FINGERPRINT,
            })
            encoded_name = urllib.parse.quote(name, safe="")
            return f"trojan://{password}@{endpoint_host}:{port}?{query}#{encoded_name}"
        except (TypeError, ValueError) as exc:
            logger.error("[TROJAN ERR] %s", exc)
            return ""
