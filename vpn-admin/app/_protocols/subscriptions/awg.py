import os
"""AWG-параметры обфускации с узла и обновление конфигов."""

from app.protocols_shared import (
    AWG_PORT_TO_INTERFACE,
    Dict,
    STANDARD_AWG_ENDPOINT_HOST,
    STANDARD_AWG_INTERFACE,
    STANDARD_AWG_PARAMS,
    STANDARD_AWG_PORT,
    Tuple,
    json,
    logger,
    os,
    parse_awg_config,
    settings,
    shlex,
    standard_awg_validation_errors,
    subprocess,
)

AWG_REMOTE_TIMEOUT_SECONDS = 10
AWG_SSH_ALIVE_INTERVAL_SECONDS = 5
AWG_SSH_ALIVE_RETRIES = 2


class AwgSubscriptionMixin:
    @staticmethod
    def _awg_runtime_command(interface: str, *fields: str, server: dict | None = None) -> list[str]:
        command = [settings.awg_path, "show", interface, *fields]
        if not server or not any(server.get(key) for key in ("ssh_host", "ssh_key", "known_hosts")):
            return ["sudo", "-n", *command]
        required = ("ssh_host", "ssh_user", "ssh_port", "ssh_key", "known_hosts")
        if any(not server.get(key) for key in required):
            raise RuntimeError("AWG catalog SSH settings are incomplete")
        if server["ssh_user"] != "root":
            command = ["sudo", "-n", *command]
        return [
            "ssh", "-4", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={server['known_hosts']}",
            "-o", f"HostKeyAlias={server['ssh_host']}",
            "-o", f"ConnectTimeout={AWG_REMOTE_TIMEOUT_SECONDS}",
            "-o", f"ServerAliveInterval={AWG_SSH_ALIVE_INTERVAL_SECONDS}",
            "-o", f"ServerAliveCountMax={AWG_SSH_ALIVE_RETRIES}", "-i", str(server["ssh_key"]),
            "-p", str(server["ssh_port"]),
            f"{server['ssh_user']}@{server['ssh_host']}",
            shlex.join(["timeout", str(AWG_REMOTE_TIMEOUT_SECONDS), *command]),
        ]

    async def get_awg_params(self, interface: str = "awg0", *, server: dict | None = None) -> Dict[str, int]:
        """
        Получает реальные параметры обфускации AmneziaWG с сервера через awg show.
        Возвращает dict с параметрами (jc, jmin, jmax, s1, s2, s3, s4, h1, h2, h3, h4, i1, i2, i3, i4, i5).
        Если параметр отсутствует в выводе, возвращает 0.
        """
        try:
            output = await self._run_cmd(*self._awg_runtime_command(interface, server=server))
        except Exception as e:
            logger.error(f"Failed to get awg params for {interface}: {e}")
            raise RuntimeError(f"cannot read {interface} parameters") from e

        params = {}
        # Парсим вывод awg show
        for line in output.splitlines():
            line = line.strip()
            line_lower = line.lower()
            # Ищем строки вида "jc: 4" или "Jc: 4"
            for key in ["jc", "jmin", "jmax", "s1", "s2", "s3", "s4", "h1", "h2", "h3", "h4", "i1", "i2", "i3", "i4", "i5"]:
                if line_lower.startswith(key + ":"):
                    val_str = line.split(":", 1)[1].strip()
                    try:
                        params[key] = int(val_str)
                    except ValueError:
                        params[key] = 0
                    break

        # Заполняем отсутствующие ключи нулями
        for key in ["jc", "jmin", "jmax", "s1", "s2", "s3", "s4", "h1", "h2", "h3", "h4", "i1", "i2", "i3", "i4", "i5"]:
            if key not in params:
                params[key] = 0

        logger.debug(f"AWG params for {interface}: {params}")
        return params
    async def get_standard_awg_runtime(self) -> Tuple[str, Dict[str, int], Dict[str, str]]:
        server_pubkey = await self._run_cmd(
            "sudo", "-n", settings.awg_path, "show", STANDARD_AWG_INTERFACE, "public-key"
        )
        params = await self.get_awg_params(STANDARD_AWG_INTERFACE)
        output = await self._run_cmd(
            "sudo", "-n", settings.awg_path, "show", STANDARD_AWG_INTERFACE, "allowed-ips"
        )
        peers = {}
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                peers[parts[0]] = parts[1]
        return server_pubkey, params, peers
    async def validate_standard_awg_for_issue(self, config_text: str, client_pubkey: str) -> None:
        parsed = parse_awg_config(config_text)
        endpoint = parsed["peer"].get("Endpoint", "")
        try:
            host, port_text = endpoint.rsplit(":", 1)
            port = int(port_text)
        except (IndexError, ValueError):
            raise RuntimeError("AWG endpoint is not in the catalog") from None
        catalog = json.loads(settings.awg15_servers_json or "[]")
        server = next((item for item in catalog if
                       str(item.get("host", "")).lower() == host.lower()
                       and int(item.get("port", 0)) == port), None)
        # Legacy local profiles remain readable; never route an unknown remote
        # endpoint to awg0 just because its port is absent from the local map.
        if server is None and (host != STANDARD_AWG_ENDPOINT_HOST or port not in AWG_PORT_TO_INTERFACE):
            raise RuntimeError("AWG endpoint is not in the catalog")
        iface_info = server or self._get_awg_interface_info(port)
        interface = iface_info["interface"]
        server_pubkey = await self._run_cmd(
            *self._awg_runtime_command(interface, "public-key", server=server)
        )
        params = await self.get_awg_params(interface, server=server)
        output = await self._run_cmd(
            *self._awg_runtime_command(interface, "allowed-ips", server=server)
        )
        peers = {}
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                peers[parts[0]] = parts[1]
        expected_params = STANDARD_AWG_PARAMS if server or port == STANDARD_AWG_PORT else params
        errors = standard_awg_validation_errors(
            config_text, server_pubkey, params, client_pubkey, peers,
            endpoint_port=port, expected_params=expected_params,
            endpoint_host=str(server["host"]) if server else STANDARD_AWG_ENDPOINT_HOST,
        )
        if errors:
            raise RuntimeError("AWG config validation failed: " + ", ".join(errors))
    async def update_awg_config_with_real_params(self, config_text: str, interface: str = "awg0") -> str:
        """
        Обновляет AWG конфиг, заменяя параметры обфускации на реальные значения с сервера.
        """
        params = await self.get_awg_params(interface)
        lines = config_text.splitlines()
        new_lines = []
        in_interface = False

        for line in lines:
            stripped = line.strip()
            if stripped == "[Interface]":
                in_interface = True
                new_lines.append(line)
            elif stripped == "[Peer]":
                in_interface = False
                new_lines.append(line)
            elif in_interface and "=" in stripped:
                key, val = stripped.split("=", 1)
                key = key.strip()
                # Если это параметр обфускации, заменяем на реальное значение
                if key.lower() in ["jc", "jmin", "jmax", "s1", "s2", "s3", "s4", "h1", "h2", "h3", "h4", "i1", "i2", "i3", "i4", "i5"]:
                    new_val = params.get(key.lower(), 0)
                    new_lines.append(f"{key} = {new_val}")
                else:
                    new_lines.append(line)
            else:
                new_lines.append(line)

        return "\n".join(new_lines)
    def generate_awg_uri(self, client_name: str, server_host: str, token: str, interface: str = "awg0") -> str:
        """
        Генерирует AmneziaWG .conf файл с реальными параметрами обфускации с сервера.
        Возвращает текст конфига в формате WireGuard/AmneziaWG.
        """
        try:
            # Используем фиксированный публичный ключ сервера (из awg0)
            server_pubkey = os.getenv("AWG_SERVER_PUBLIC_KEY", "")
            # Генерируем пару ключей для клиента
            privkey = subprocess.run(["wg", "genkey"], capture_output=True, text=True).stdout.strip()
            pubkey = subprocess.run(["wg", "pubkey"], input=privkey, capture_output=True, text=True).stdout.strip()

            # Получаем реальные параметры обфускации (синхронно, т.к. эта функция не async)
            # Используем asyncio.run для вызова async функции (в реальности лучше сделать generate_awg_uri асинхронной,
            # но для совместимости оставим синхронный вызов с asyncio.run)
            import asyncio
            params = asyncio.run(self.get_awg_params(interface))

            # Формируем конфиг с реальными параметрами
            config_lines = [
                "[Interface]",
                f"PrivateKey = {privkey}",
                "Address = 10.8.0.100/32",
                "DNS = 1.1.1.1",
                "MTU = 1280",
                f"Jc = {params.get('jc', 0)}",
                f"Jmin = {params.get('jmin', 0)}",
                f"Jmax = {params.get('jmax', 0)}",
                f"S1 = {params.get('s1', 0)}",
                f"S2 = {params.get('s2', 0)}",
                f"S3 = {params.get('s3', 0)}",
                f"S4 = {params.get('s4', 0)}",
                f"H1 = {params.get('h1', 0)}",
                f"H2 = {params.get('h2', 0)}",
                f"H3 = {params.get('h3', 0)}",
                f"H4 = {params.get('h4', 0)}",
                f"I1 = {params.get('i1', 0)}",
                "",
                "[Peer]",
                f"PublicKey = {server_pubkey}",
                f"Endpoint = awg.deytt.space:51820",
                "AllowedIPs = 0.0.0.0/0",
                "PersistentKeepalive = 25"
            ]

            config_text = "\n".join(config_lines)
            return config_text
        except Exception as e:
            logger.error("[AWG CONF ERR] %s", e)
            return ""
