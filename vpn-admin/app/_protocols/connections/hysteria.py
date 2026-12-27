"""Hysteria2: генерация профилей, обфускация, подписки."""

from app.protocols_shared import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
    logger,
    re,
    settings,
    subprocess,
    urllib,
)


class HysteriaMixin:
    @staticmethod
    def _hysteria_cert_hash() -> str:
        configured = (
            settings.hysteria_cert_pin_sha256.strip().replace(":", "").lower()
        )
        if configured:
            if not re.fullmatch(r"[0-9a-f]{64}", configured):
                raise ValueError(
                    "HYSTERIA_CERT_PIN_SHA256 must contain 64 hexadecimal characters"
                )
            return configured

        res = subprocess.run(
            [
                settings.openssl_path,
                "x509",
                "-in",
                str(settings.hysteria_cert),
                "-noout",
                "-fingerprint",
                "-sha256",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip().split("=", 1)[1].replace(":", "").lower()
    def generate_hysteria(self, name: str, server_host: str, profile: Optional[Dict] = None,
                          password_override: Optional[str] = None, *, endpoint_host: Optional[str] = None,
                          sni_host: Optional[str] = None,
                          location_label: str = "", include_cert_pin: bool = True,
                          include_obfs: bool = True,
                          port_override: Optional[str] = None) -> Tuple[str, str, str]:
        """Генерирует Hysteria2 URI. Если profile задан — использует параметры из профиля.
        Возвращает (config_uri, password, server_host).

        Имя в URI формируется из display_name профиля (с флажками и номерами обходов).
        Использует домен из server_url вместо IP для корректной проверки TLS сертификата.

        Args:
            name: Имя клиента для отображения в URI
            profile: Профиль обхода из БД
            password_override: Уникальный пароль для клиента (для индивидуальной блокировки).
                             Если не задан — используется глобальный пароль из настроек.
        """
        try:
            pwd = password_override if password_override else settings.hysteria_password
            cert_param = ""
            if include_cert_pin:
                cert_hash = self._hysteria_cert_hash()
                # The primary edge uses a self-signed certificate. Hysteria
                # requires insecure together with pinSHA256 for this mode; the
                # pin still authenticates the exact server certificate.
                cert_param = f"&insecure=1&pinSHA256={cert_hash}"

            # Используем хост для VPN-эндпоинтов из настроек (multi.deytt.space)
            srv_host = endpoint_host or settings.vpn_endpoint_host or server_host

            # Fallback на IP если домен не удалось извлечь
            if not srv_host:
                with open(settings.server_endpoint) as f: ep = f.read().strip()
                srv_host = ep.split(":")[0] if ":" in ep else ep

            # Параметры из профиля или дефолтные
            port = settings.hy_port
            # SNI должен совпадать с доменом сертификата для корректной TLS проверки
            sni = srv_host  # Используем домен сервера (совпадает с CN/SAN сертификата)
            uri_name = name  # fallback

            # Параметры обфускации (из профиля)
            obfs_params = ""

            if profile and profile.get("protocol") == "hysteria2":
                config = profile.get("config", {})
                port = profile.get("port", port)
                sni = config.get("sni", sni)
                # Используем display_name из профиля для красивого имени
                display_name = profile.get("display_name", "")
                if display_name:
                    uri_name = display_name
                if location_label:
                    clean_name = re.sub(r"^(?:🇳🇱|🇵🇱)\s*", "", uri_name)
                    uri_name = f"{location_label} {clean_name}"

                # Добавляем параметры обфускации если есть в конфиге
                # The primary NL profile keeps its obfs secret in the service
                # environment rather than in the database/config JSON.
                obfs_type = config.get("obfs", "")
                obfs_password = config.get("obfs_password", "")
                if include_obfs and settings.hysteria_obfs_password:
                    obfs_type = obfs_type or "salamander"
                    obfs_password = obfs_password or settings.hysteria_obfs_password
                if include_obfs and obfs_type and obfs_password:
                    obfs_params = f"&obfs={obfs_type}&obfs-password={obfs_password}"

            hop_params = ""
            if port_override:
                port_spec = self._validate_hysteria_port_spec(port_override)
                port = port_spec.split(",", 1)[0].split("-", 1)[0]
                hop_params = (
                    f"&port={urllib.parse.quote(port_spec, safe=',-')}"
                    "&mportHopInt=30"
                )

            # The primary NL endpoint may use a masquerade profile SNI while
            # remote edge endpoints must use their own certificate hostname.
            if sni_host:
                sni = sni_host.strip()
            elif (
                endpoint_host
                and endpoint_host != server_host
                and endpoint_host != settings.hysteria_endpoint_host.strip()
            ):
                sni = srv_host

            # URL-кодируем fragment (имя после #) для совместимости с мобильными клиентами
            # Кириллица, пробелы и эмодзи должны быть percent-encoded согласно RFC 3986
            encoded_name = urllib.parse.quote(uri_name, safe='')
            return f"hy2://{pwd}@{srv_host}:{port}?sni={sni}{cert_param}{obfs_params}{hop_params}#{encoded_name}", pwd, srv_host
        except Exception as e:
            logger.error("[HYSTERIA ERR] %s", e)
            return "", "", ""
    @staticmethod
    def _validate_hysteria_port_spec(value: str) -> str:
        """Проверить безопасный Hysteria multi-port spec для URI."""
        value = str(value).strip()
        if not value or not re.fullmatch(r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*", value):
            raise ValueError("некорректный диапазон портов Hysteria")
        for part in value.split(","):
            bounds = [int(item) for item in part.split("-")]
            if any(port < 1 or port > 65535 for port in bounds):
                raise ValueError("порт Hysteria вне диапазона 1..65535")
            if len(bounds) == 2 and bounds[0] > bounds[1]:
                raise ValueError("начало диапазона Hysteria больше конца")
        return value
    @staticmethod
    def _build_hysteria2_outbound(
        tag: str,
        server: str,
        port: Any,
        password: str,
        sni: str,
        config: Dict[str, Any],
        *,
        certificate: str = "",
        detour: str = "",
    ) -> Dict[str, Any]:
        """Собрать Sing-box outbound Hysteria2 с единым набором параметров."""
        outbound: Dict[str, Any] = {
            "type": "hysteria2",
            "tag": tag,
            "server": server,
            "password": password,
            "tls": {
                "enabled": True,
                "server_name": sni,
            },
            "up_mbps": 100,
            "down_mbps": 100,
        }
        if certificate:
            outbound["tls"]["certificate"] = certificate

        port_text = str(port).strip()
        if port_text.isdigit():
            primary_port = int(port_text)
            outbound["server_port"] = primary_port
        else:
            port_ranges = []
            for item in port_text.split(","):
                normalized = item.strip()
                if normalized:
                    if normalized.isdigit():
                        port_ranges.append(f"{normalized}:{normalized}")
                    else:
                        port_ranges.append(normalized.replace("-", ":"))
            if not port_ranges:
                raise ValueError("Hysteria2 port specification is empty")
            outbound["server_ports"] = port_ranges
            outbound["hop_interval"] = "30s"

        obfs_type = config.get("obfs", "")
        obfs_password = config.get("obfs_password", "")
        if obfs_type and obfs_password:
            outbound["obfs"] = {
                "type": obfs_type,
                "password": obfs_password,
            }
        if detour:
            outbound["detour"] = detour
        return outbound
    async def generate_hysteria_subscription(self, name: str, server_host: str, db) -> Dict:
        """Генерирует Hysteria2 ПОДПИСКУ через токен (не отдельные URI).
        Возвращает dict с sub_token и hysteria_sub_url для использования в Happ/Hiddify.
        Токен привязывается к клиенту в БД, подписка генерируется динамически через /sub/token/{token}."""
        import secrets

        result = {"sub_token": "", "hysteria_sub_url": ""}

        # Генерируем уникальный токен подписки
        sub_token = secrets.token_urlsafe(32)
        result["sub_token"] = sub_token
        # Сохраняем совместимость с прежними подписками Happ/Hiddify.
        subscription_host = (
            getattr(settings, "happ_subscription_host", "").strip()
            or settings.happ_auto_pick_host.strip()
            or server_host
        )
        result["hysteria_sub_url"] = (
            f"https://{subscription_host}/sub/token/{sub_token}?format=hysteria"
        )

        return result
    def generate_hysteria_multi(self, name: str, profiles: List[Dict]) -> Tuple[str, str, str]:
        """DEPRECATED: Используйте generate_hysteria_subscription() для создания подписки.
        Генерирует НЕСКОЛЬКО Hysteria2 URI (по одному на каждый профиль).
        Все используют один и тот же пароль. В Happ каждый URI = отдельный вариант подключения.
        Возвращает (all_uris_separated_by_newline, password, server_ip)."""
        try:
            pwd = settings.hysteria_password
            cert_hash = self._hysteria_cert_hash()
            with open(settings.server_endpoint) as f: ep = f.read().strip()
            srv_ip = ep.split(":")[0] if ":" in ep else ep

            uris = []
            for profile in profiles:
                if profile.get("protocol") != "hysteria2":
                    continue
                config = profile.get("config", {})
                port = profile.get("port", settings.hy_port)
                sni = config.get("sni", srv_ip)
                display_name = profile.get("display_name", profile.get("name", "default"))

                # Добавляем параметры обфускации если есть
                obfs_params = ""
                obfs_type = config.get("obfs", "")
                obfs_password = config.get("obfs_password", "")
                if obfs_type and obfs_password:
                    obfs_params = f"&obfs={obfs_type}&obfs-password={obfs_password}"

                # URL-кодируем fragment для совместимости с мобильными клиентами
                raw_tag = f"{name}_{display_name}"
                encoded_tag = urllib.parse.quote(raw_tag, safe='')
                uri = f"hy2://{pwd}@{srv_ip}:{port}?sni={sni}&pinSHA256={cert_hash}{obfs_params}#{encoded_tag}"
                uris.append(uri)

            if not uris:
                # Fallback: один дефолтный URI
                return f"hy2://{pwd}@{srv_ip}:{settings.hy_port}?sni={srv_ip}&pinSHA256={cert_hash}#{name}", pwd, srv_ip

            return "\n".join(uris), pwd, srv_ip
        except Exception as e:
            logger.error("[HYSTERIA MULTI ERR] %s", e)
            return "", "", ""
