"""Awg responsibilities for ProtocolManager."""

from contextlib import asynccontextmanager
from pathlib import Path
import sys
import tempfile

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows test runner compatibility
    fcntl = None

from app.protocols_shared import (
    AMNEZIA_ISOLATED_MTU,
    AMNEZIA_ISOLATED_PORT,
    AWG_PORT_TO_INTERFACE,
    Dict,
    List,
    Optional,
    STANDARD_AWG_ENDPOINT_HOST,
    STANDARD_AWG_MTU,
    STANDARD_AWG_PARAMS_TEXT,
    STANDARD_AWG_PORT,
    STANDARD_AWG_RUNTIME_HEADERS,
    Tuple,
    _without_peer_block,
    asyncio,
    base64,
    json,
    logger,
    os,
    parse_awg_config,
    re,
    settings,
    shlex,
    zlib,
)
from app.awg_config import allocate_free_awg_ip

_admin_awg_conf_lock = asyncio.Lock()
_awg_ip_alloc_lock = asyncio.Lock()


def _detect_local_subnet_cidr(conf_path: str, subnet_base: str) -> str:
    try:
        for raw_line in Path(conf_path).read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line.lower().startswith("address") and "=" in line:
                addr = line.split("=", 1)[1].split(",", 1)[0].strip()
                if "/" in addr:
                    return addr
    except OSError:
        pass
    return f"{subnet_base}0/24"


@asynccontextmanager
async def awg_ip_allocation_lock(db, port: int = 51820):
    """Serialize AWG IP allocation across coroutines and Postgres workers."""
    async with _awg_ip_alloc_lock:
        try:
            in_tx = getattr(db, "in_transaction", None)
            if callable(in_tx) and in_tx() is True:
                await db.execute("SELECT pg_advisory_xact_lock(842100, ?)", (int(port),))
        except Exception:
            # SQLite/mock DB connections do not support Postgres advisory locks.
            pass
        yield


def _read_text_stripped(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def _append_peer_line(conf_path: str, pubkey: str, ip: str) -> None:
    with open(conf_path, "a", encoding="utf-8") as f:
        f.write(f"\n[Peer]\nPublicKey = {pubkey}\nAllowedIPs = {ip}/32\n")


def _read_lines(conf_path: str) -> list[str]:
    with open(conf_path, "r", encoding="utf-8") as f:
        return f.readlines()


def _replace_lines_atomically(conf_path: str, new_lines: list[str]) -> None:
    directory = os.path.dirname(conf_path) or "."
    fd, temp_path = tempfile.mkstemp(prefix=".awg-peer-", dir=directory, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temp_path, os.stat(conf_path).st_mode & 0o777)
        os.replace(temp_path, conf_path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _unlock_and_close(lock_fd) -> None:
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        lock_fd.close()
    except OSError:
        pass


def _resolve_awg_lock_path(conf_path: str) -> str:
    run_lock_dir = Path("/run/lock")
    if run_lock_dir.is_dir() and os.access(run_lock_dir, os.W_OK):
        return str(run_lock_dir / "sync_awg.lock")
    conf_parent = Path(conf_path).parent
    if conf_parent.is_dir() and os.access(conf_parent, os.W_OK):
        return str(conf_parent / f".{Path(conf_path).name}.lock")
    return os.path.join(tempfile.gettempdir(), "sync_awg.lock")


@asynccontextmanager
async def _awg_config_lock(conf_path: str):
    async with _admin_awg_conf_lock:
        lock_fd = None
        if fcntl is not None:
            lock_path = _resolve_awg_lock_path(conf_path)
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            raw_fd = await asyncio.to_thread(os.open, lock_path, flags, 0o600)
            lock_fd = os.fdopen(raw_fd, "r+")
            await asyncio.to_thread(fcntl.flock, lock_fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if lock_fd is not None:
                await asyncio.to_thread(_unlock_and_close, lock_fd)


class AwgMixin:
    def _get_awg_interface_info(self, port: int) -> Dict:
        """Возвращает интерфейс, конф и подсеть для AWG порта"""
        return AWG_PORT_TO_INTERFACE.get(port, AWG_PORT_TO_INTERFACE[51820])

    async def generate_amneziawg(self, name: str, db, profile_id: Optional[int] = None, isolated: bool = False) -> Tuple[str, str, str]:
        """Генерирует AmneziaWG конфиг.

        Новая выдача использует только канонический стандартный профиль AWG
        1.5. Старые profile_id/isolated оставлены для чтения и отзыва ранее
        созданных записей, но не должны порождать новые варианты.
        """
        priv = await self._run_cmd(settings.awg_path, "genkey")
        pub = await self._run_cmd(settings.awg_path, "pubkey", input_data=priv.encode())
        srv_pub = await asyncio.to_thread(_read_text_stripped, settings.server_pubkey)
        await asyncio.to_thread(_read_text_stripped, settings.server_endpoint)

        # Определяем порт, MTU и параметры обфускации
        awg_params = settings.awg_params
        awg31_params = ""
        port = STANDARD_AWG_PORT
        mtu_value = STANDARD_AWG_MTU

        if isolated:
            port = AMNEZIA_ISOLATED_PORT
            mtu_value = AMNEZIA_ISOLATED_MTU
        elif profile_id:
            profile = await self.get_profile_by_id(db, profile_id)
            if profile and (
                profile["protocol"] != "amneziawg"
                or profile.get("name") != "default"
                or int(profile.get("port") or STANDARD_AWG_PORT) != STANDARD_AWG_PORT
            ):
                raise ValueError("доступен только стандартный профиль AmneziaWG 1.5")
            if profile and profile["protocol"] == "amneziawg":
                awg_params = profile["config"].get("awg_params", awg_params)
                port = profile.get("port", port)

        # Получаем интерфейс и подсеть для этого порта
        iface_info = self._get_awg_interface_info(port)
        subnet_base = iface_info["subnet_base"]

        # Извлекаем IP из server_endpoint и используем порт профиля
        srv_ip = STANDARD_AWG_ENDPOINT_HOST
        if port == STANDARD_AWG_PORT:
            awg_params = STANDARD_AWG_PARAMS_TEXT
        if port == settings.awg31_port:
            if not settings.awg31_beta_enabled:
                raise RuntimeError("AmneziaWG 3.1 beta is disabled")
            if not settings.awg31_header_protection_key:
                raise RuntimeError("AWG 3.1 HeaderProtectionKey is not configured")
            awg31_params = "\n".join((
                f"HeaderProtectionKey = {settings.awg31_header_protection_key}",
                f"RandomTrailers = {'on' if settings.awg31_random_trailers else 'off'}",
                f"DisableCookies = {'on' if settings.awg31_disable_cookies else 'off'}",
            ))
        endpoint = f"{srv_ip}:{port}"

        # Учитываем IP обоих AWG-режимов, чтобы изолированные клиенты
        # не пересекались внутри своей подсети 10.8.2.0/24.
        cur = await db.execute(
            "SELECT ip_address, config FROM clients "
            "WHERE type IN ('wireguard', 'wireguard31', 'amnezia_isolated') AND is_active=1"
        )
        used_ips = set()
        for row in await cur.fetchall():
            parsed_ip = parse_awg_config(str(row[1] or ""))["interface"].get(
                "Address", ""
            ).split("/", 1)[0].strip()
            candidate_ip = parsed_ip or str(row[0] or "").strip()
            if candidate_ip:
                used_ips.add(candidate_ip)
        subnet_cidr = iface_info.get("subnet_cidr") or await asyncio.to_thread(
            _detect_local_subnet_cidr, iface_info["conf"], subnet_base
        )
        ip = allocate_free_awg_ip(
            used_ips, subnet_cidr=subnet_cidr, subnet_base=subnet_base
        )
        if not ip:
            raise Exception("Нет свободных IP-адресов")

        cfg = (
            f"[Interface]\nPrivateKey = {priv}\nAddress = {ip}/32\n"
            f"DNS = 1.1.1.1\nMTU = {mtu_value}\n{awg_params}\n"
            f"{awg31_params + chr(10) if awg31_params else ''}\n"
            f"[Peer]\nPublicKey = {srv_pub}\nEndpoint = {endpoint}\n"
            "AllowedIPs = 0.0.0.0/0\nPersistentKeepalive = 25"
        )
        return cfg, pub, ip

    @staticmethod
    def config_to_vpn_key(config_dict: Dict) -> str:
        """Конвертирует JSON-конфиг в vpn:// ключ.

        Формат: zlib compress → prepend 4-byte size (Qt qCompress) → URL-safe base64 → 'vpn://' prefix.

        AmneziaVPN использует Qt qCompress формат:
        - 4 байта размера данных (big-endian uint32)
        - zlib compressed JSON
        - URL-safe base64 без padding

        См. https://doc.qt.io/qt-6/qbytearray.html#qCompress
        """
        json_bytes = json.dumps(config_dict, separators=(",", ":")).encode("utf-8")
        compressed = zlib.compress(json_bytes)
        # Qt qCompress: prepend 4-byte uncompressed size (big-endian)
        size_bytes = len(json_bytes).to_bytes(4, byteorder="big")
        compressed_with_size = size_bytes + compressed
        b64_encoded = base64.urlsafe_b64encode(compressed_with_size).decode("utf-8").rstrip("=")
        return f"vpn://{b64_encoded}"

    @staticmethod
    def awg_config_to_vpn_key(
        cfg_text: str, srv_ip: str, port: int, description: str = "deytt"
    ) -> str:
        """Конвертирует стандартный AWG .conf в импортируемый ключ AmneziaVPN."""
        params = {}
        current_section = None

        # Older stored configs explicitly contain H1-H4 = 0. The server treats
        # zero as "use the native WireGuard message type", but Android's AWG
        # importer treats four explicit zeros as overlapping headers and fails
        # before the first handshake. Keep custom non-zero headers intact while
        # materializing the server defaults in the client-facing config.
        client_cfg_text = cfg_text
        for header, runtime_value in STANDARD_AWG_RUNTIME_HEADERS.items():
            zero_header = re.compile(
                rf"(?m)^(\s*{re.escape(header)}\s*=\s*)[+-]?0+\s*$"
            )
            client_cfg_text = zero_header.sub(
                lambda match, value=runtime_value: f"{match.group(1)}{value}",
                client_cfg_text,
            )

        for source_line in cfg_text.splitlines():
            line = source_line.strip()
            if line == "[Interface]":
                current_section = "interface"
                continue
            if line == "[Peer]":
                current_section = "peer"
                continue
            if "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()

            if current_section == "interface":
                if key == "PrivateKey":
                    params["client_privkey"] = value
                elif key == "Address":
                    params["client_ip"] = value
                elif key == "DNS":
                    params["dns"] = value
                elif key == "MTU":
                    params["mtu"] = value
                elif key in ("Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4",
                             "H1", "H2", "H3", "H4", "I1", "I2", "I3", "I4", "I5",
                             "HeaderProtectionKey", "RandomTrailers", "DisableCookies"):
                    params[key.lower()] = value
            elif current_section == "peer":
                if key == "PublicKey":
                    params["server_pubkey"] = value
                elif key == "Endpoint":
                    if ":" in value:
                        ep_host, ep_port = value.rsplit(":", 1)
                        params["host"] = ep_host
                        params["port"] = int(ep_port)
                    else:
                        params["host"] = value
                        params["port"] = port
                elif key == "AllowedIPs":
                    params["allowed_ips"] = value
                elif key == "PersistentKeepalive":
                    params["persistent_keepalive"] = value

        dns_values = [value.strip() for value in params.get("dns", "1.1.1.1").split(",") if value.strip()]
        allowed_ips = [
            value.strip()
            for value in params.get("allowed_ips", "0.0.0.0/0").split(",")
            if value.strip()
        ]
        last_config = {
            "hostName": params.get("host", srv_ip),
            "port": params.get("port", port),
            "transport_proto": "udp",
            "client_priv_key": params.get("client_privkey", ""),
            "client_ip": params.get("client_ip", ""),
            "server_pub_key": params.get("server_pubkey", ""),
            "config": client_cfg_text.strip(),
            "dns1": dns_values[0] if dns_values else "1.1.1.1",
            "mtu": str(params.get("mtu", STANDARD_AWG_MTU)),
            "persistent_keep_alive": str(params.get("persistent_keepalive", "25")),
            "allowed_ips": allowed_ips,
        }

        for source_key, target_key in (
            ("jc", "Jc"), ("jmin", "Jmin"), ("jmax", "Jmax"),
            ("s1", "S1"), ("s2", "S2"), ("s3", "S3"), ("s4", "S4"),
            ("h1", "H1"), ("h2", "H2"), ("h3", "H3"), ("h4", "H4"),
            ("i1", "I1"), ("i2", "I2"), ("i3", "I3"), ("i4", "I4"),
            ("i5", "I5"), ("headerprotectionkey", "HeaderProtectionKey"),
            ("randomtrailers", "RandomTrailers"), ("disablecookies", "DisableCookies"),
        ):
            if source_key in params:
                last_config[target_key] = str(params[source_key])

        # Android requires all four magic headers. When omitted on the server,
        # awg-go uses the native WireGuard message types 1..4. Four explicit
        # zeros are invalid because their ranges overlap.
        for header, value in STANDARD_AWG_RUNTIME_HEADERS.items():
            raw_header = str(last_config.get(header, "")).strip()
            try:
                header_is_unset = not raw_header or int(raw_header) == 0
            except ValueError:
                header_is_unset = False
            if header_is_unset:
                last_config[header] = value

        vpn_config = {
            "containers": [{
                "container": "amnezia-awg",
                "awg": {
                    "isThirdPartyConfig": True,
                    "last_config": json.dumps(last_config, separators=(",", ":")),
                    "port": str(params.get("port", port)),
                    "transport_proto": "udp",
                },
            }],
            "defaultContainer": "amnezia-awg",
            "description": description,
            "hostName": params.get("host", srv_ip),
            "dns1": dns_values[0] if dns_values else "1.1.1.1",
            "dns2": dns_values[1] if len(dns_values) > 1 else "8.8.4.4",
        }

        return AwgMixin.config_to_vpn_key(vpn_config)

    @staticmethod
    def awg_configs_to_vpn_key(
        configs: list[dict], description: str = "deytt"
    ) -> str:
        """Собрать несколько валидных AWG endpoint'ов в один ``vpn://``.

        Каждый элемент должен содержать ``config``, ``host`` и ``port``;
        ``name`` используется только для уникального имени контейнера. Старый
        single-config builder остаётся источником формата, чтобы пакет из
        одного сервера не менялся.
        """
        if not configs:
            raise ValueError("AWG config list is empty")

        containers = []
        used_names: set[str] = set()
        for index, item in enumerate(configs, start=1):
            cfg_text = str(item.get("config") or "").strip()
            host = str(item.get("host") or "").strip()
            try:
                port = int(item.get("port"))
            except (TypeError, ValueError) as exc:
                raise ValueError("AWG endpoint port is invalid") from exc
            if not cfg_text or not host or not 1 <= port <= 65535:
                raise ValueError("AWG endpoint is incomplete")

            single_key = AwgMixin.awg_config_to_vpn_key(
                cfg_text, host, port, str(item.get("description") or description)
            )
            encoded = single_key.removeprefix("vpn://")
            encoded += "=" * (-len(encoded) % 4)
            compressed = base64.urlsafe_b64decode(encoded)
            payload = json.loads(zlib.decompress(compressed[4:]))
            for container in payload.get("containers", []):
                raw_name = str(item.get("name") or host).lower()
                safe_name = re.sub(r"[^a-z0-9]+", "-", raw_name).strip("-")
                if not safe_name:
                    safe_name = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-")
                safe_name = safe_name or f"server-{index}"
                container_name = f"amnezia-awg-{safe_name}"
                if container_name in used_names:
                    container_name = f"{container_name}-{index}"
                used_names.add(container_name)
                container["container"] = container_name
                containers.append(container)

        if not containers:
            raise ValueError("AWG config list has no containers")
        return AwgMixin.config_to_vpn_key({
            "containers": containers,
            "defaultContainer": containers[0]["container"],
            "description": description,
        })

    async def add_awg_peer(self, pubkey: str, ip: str, port: int = 51820) -> bool:
        """Добавляет пира в нужный AWG интерфейс в зависимости от порта профиля"""
        # Валидация формата WireGuard pubkey (base64, 32 байта = 44 символа)
        if not re.match(r'^[A-Za-z0-9+/=]{43,44}$', pubkey):
            raise ValueError(f"Invalid WireGuard pubkey format: {pubkey[:20]}...")

        iface_info = self._get_awg_interface_info(port)
        interface = iface_info["interface"]
        conf_path = iface_info["conf"]
        try:
            async with _awg_config_lock(conf_path):
                await self._run_cmd("sudo", settings.awg_path, "set", interface, "peer", pubkey, "allowed-ips", f"{ip}/32")
                await asyncio.to_thread(_append_peer_line, conf_path, pubkey, ip)
            return True
        except Exception as e:
            logger.error("[AWG ADD ERR] interface=%s: %s", interface, e)
            return False

    def _find_remote_awg_server(self, host: str, port: int) -> Optional[Dict]:
        if settings is None or not host:
            return None
        required = ("ssh_host", "ssh_port", "ssh_user", "ssh_key", "known_hosts")
        for raw_json in (
            getattr(settings, "awg15_servers_json", "[]"),
            getattr(settings, "awg31_servers_json", "[]"),
        ):
            try:
                catalog = json.loads(raw_json or "[]")
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(catalog, list):
                continue
            for server in catalog:
                if not isinstance(server, dict):
                    continue
                if int(server.get("port", 0) or 0) != int(port or 0):
                    continue
                if str(server.get("host", "")).lower() != host.strip().lower():
                    continue
                if all(server.get(key) for key in required):
                    return server
        return None

    @staticmethod
    def _remote_awg_ssh_args(server: Dict, command: str) -> List[str]:
        return [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={server['known_hosts']}",
            "-o", f"HostKeyAlias={server['ssh_host']}",
            "-o", "ConnectTimeout=10",
            "-i", str(server["ssh_key"]),
            "-p", str(server["ssh_port"]),
            f"{server['ssh_user']}@{server['ssh_host']}",
            command,
        ]

    @staticmethod
    def _remote_privileged_command(server: Dict, command: str) -> str:
        if str(server.get("ssh_user")) == "root":
            return command
        return shlex.join(["sudo", "-n", "sh", "-c", command])

    async def remove_awg_peer(self, pubkey: str, port: int = 51820, host: str = "") -> bool:
        """Удаляет пира из нужного AWG интерфейса (локального или удалённого)"""
        # Валидация формата WireGuard pubkey
        if not re.match(r'^[A-Za-z0-9+/=]{43,44}$', pubkey):
            raise ValueError(f"Invalid WireGuard pubkey format: {pubkey[:20]}...")

        iface_info = self._get_awg_interface_info(port)
        remote_server = self._find_remote_awg_server(host, port)
        interface = (remote_server or {}).get("interface") or iface_info["interface"]
        conf_path = str((remote_server or {}).get("conf") or iface_info["conf"])
        runtime_removed = False
        allowed_ips = "0.0.0.0/0"
        if remote_server is not None:
            prefix = [] if str(remote_server.get("ssh_user")) == "root" else ["sudo", "-n"]
            try:
                remove_cmd = shlex.join([*prefix, settings.awg_path, "set", interface, "peer", pubkey, "remove"])
                await self._run_cmd(*self._remote_awg_ssh_args(remote_server, remove_cmd))
                runtime_removed = True
                read_cmd = self._remote_privileged_command(
                    remote_server, f"cat -- {shlex.quote(conf_path)}"
                )
                raw_conf = await self._run_cmd(*self._remote_awg_ssh_args(remote_server, read_cmd))
                lines = (raw_conf + "\n").splitlines(keepends=True) if raw_conf else []
                block_start = next(
                    (
                        index for index, line in enumerate(lines)
                        if line.strip() == "[Peer]"
                        and any(
                            peer_line.strip().startswith("PublicKey")
                            and "=" in peer_line
                            and peer_line.split("=", 1)[1].strip() == pubkey
                            for peer_line in lines[index:next(
                                (end for end in range(index + 1, len(lines))
                                 if lines[end].strip().startswith("[")),
                                len(lines),
                            )]
                        )
                    ),
                    None,
                )
                if block_start is None:
                    return True
                block_end = next(
                    (end for end in range(block_start + 1, len(lines))
                     if lines[end].strip().startswith("[")),
                    len(lines),
                )
                for line in lines[block_start:block_end]:
                    if line.strip().startswith("AllowedIPs") and "=" in line:
                        allowed_ips = line.split("=", 1)[1].strip()
                        break
                new_lines = _without_peer_block(lines, pubkey)
                quoted_path = shlex.quote(conf_path)
                write_cmd = self._remote_privileged_command(
                    remote_server,
                    "tmp=$(mktemp); trap 'rm -f \"$tmp\"' EXIT; "
                    f"cat > \"$tmp\"; chmod --reference={quoted_path} \"$tmp\"; "
                    f"mv -- \"$tmp\" {quoted_path}",
                )
                await self._run_cmd(
                    *self._remote_awg_ssh_args(remote_server, write_cmd),
                    input_data="".join(new_lines).encode("utf-8"),
                )
                return True
            except Exception as e:
                logger.error("[AWG REMOTE REMOVE ERR] host=%s interface=%s: %s", host, interface, e)
                if runtime_removed:
                    try:
                        rollback_cmd = shlex.join([
                            *prefix, settings.awg_path, "set", interface,
                            "peer", pubkey, "allowed-ips", allowed_ips,
                        ])
                        await self._run_cmd(*self._remote_awg_ssh_args(remote_server, rollback_cmd))
                    except Exception:  # noqa: BLE001
                        logger.exception("[AWG REMOTE REMOVE ROLLBACK ERR] host=%s interface=%s", host, interface)
                return False

        if (
            sys.platform.startswith("linux")
            and not os.path.exists(f"/sys/class/net/{interface}")
            and not os.path.exists(conf_path)
        ):
            logger.info("[AWG REMOVE SKIP] interface=%s absent on host", interface)
            return True

        try:
            async with _awg_config_lock(conf_path):
                await self._run_cmd("sudo", settings.awg_path, "set", interface, "peer", pubkey, "remove")
                runtime_removed = True
                lines = await asyncio.to_thread(_read_lines, conf_path)
                block_start = next(
                    (
                        index for index, line in enumerate(lines)
                        if line.strip() == "[Peer]"
                        and any(
                            peer_line.strip().startswith("PublicKey")
                            and "=" in peer_line
                            and peer_line.split("=", 1)[1].strip() == pubkey
                            for peer_line in lines[index:next(
                                (end for end in range(index + 1, len(lines))
                                 if lines[end].strip().startswith("[")),
                                len(lines),
                            )]
                        )
                    ),
                    None,
                )
                if block_start is None:
                    return True
                block_end = next(
                    (end for end in range(block_start + 1, len(lines))
                     if lines[end].strip().startswith("[")),
                    len(lines),
                )
                for line in lines[block_start:block_end]:
                    if line.strip().startswith("AllowedIPs") and "=" in line:
                        allowed_ips = line.split("=", 1)[1].strip()
                        break
                new_lines = _without_peer_block(lines, pubkey)
                await asyncio.to_thread(_replace_lines_atomically, conf_path, new_lines)
            return True
        except Exception as e:
            if "no such device" in str(e).lower() and not os.path.exists(conf_path):
                logger.info("[AWG REMOVE SKIP] interface=%s no such device and no config", interface)
                return True
            logger.error("[AWG REMOVE ERR] interface=%s: %s", interface, e)
            if runtime_removed:
                try:
                    await self._run_cmd(
                        "sudo", settings.awg_path, "set", interface,
                        "peer", pubkey, "allowed-ips", allowed_ips,
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("[AWG REMOVE ROLLBACK ERR] interface=%s", interface)
            return False
