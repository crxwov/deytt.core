"""Генерация, проверка runtime и удаление AmneziaWG-пиров."""

import asyncio
import base64
from contextlib import asynccontextmanager
import json
import os
import shlex
import tempfile
import zlib
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows test runner compatibility
    fcntl = None

from awg_config import (
    STANDARD_AWG_ENDPOINT_HOST,
    STANDARD_AWG_INTERFACE,
    STANDARD_AWG_MTU,
    STANDARD_AWG_PARAMS,
    STANDARD_AWG_PARAMS_TEXT,
    STANDARD_AWG_PORT,
    STANDARD_AWG_RUNTIME_HEADERS,
    allocate_free_awg_ip,
    awg31_validation_errors,
    parse_awg_config,
    standard_awg_validation_errors,
)

_conf_file_lock = asyncio.Lock()


def _unlock_and_close(lock_fd) -> None:
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        lock_fd.close()
    except OSError:
        pass


def _append_peer_line(conf_path: str | Path, pubkey: str, ip: str) -> None:
    with open(conf_path, "a", encoding="utf-8") as stream:
        stream.write(f"\n[Peer]\nPublicKey = {pubkey}\nAllowedIPs = {ip}/32\n")


def _read_text_stripped(path: str | Path) -> str:
    with open(path, encoding="utf-8") as stream:
        return stream.read().strip()


def _resolve_awg_lock_path(conf_path: str | Path) -> str:
    run_lock_dir = Path("/run/lock")
    if run_lock_dir.is_dir() and os.access(run_lock_dir, os.W_OK):
        return str(run_lock_dir / "sync_awg.lock")
    conf_parent = Path(conf_path).parent
    if conf_parent.is_dir() and os.access(conf_parent, os.W_OK):
        return str(conf_parent / f".{Path(conf_path).name}.lock")
    raise RuntimeError("No safe writable lock directory available for AWG config lock")


@asynccontextmanager
async def _awg_config_lock(conf_path: str | Path):
    """Serialize local AWG config modifications across coroutines and processes."""
    async with _conf_file_lock:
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


def get_awg_params(port: int) -> str:
    params_map = {
        51820: (
            "Jc = 4\nJmin = 40\nJmax = 70\nS1 = 17\nS2 = 11\nI1 = 3"
        ),
    }
    return params_map.get(port, params_map[STANDARD_AWG_PORT])


def get_awg31_params_from_text(config_text: str) -> str:
    """Read the public 3.1 profile from the server interface config.

    The server config is the single source of truth for values that must be
    identical on both sides.  Secret material is only copied into the client
    config returned to the owner of that client and is never logged.
    """
    errors = awg31_validation_errors(config_text)
    if errors:
        raise RuntimeError("AWG 3.1 server config is invalid: " + ", ".join(errors))
    interface = parse_awg_config(config_text)["interface"]
    fields = (
        "Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4",
        "H1", "H2", "H3", "H4", "I1", "HeaderProtectionKey",
        "RandomTrailers", "DisableCookies",
    )
    return "\n".join(
        f"{field} = {interface[field]}"
        for field in fields
        if interface.get(field, "").strip()
    )


def get_awg31_params(config_path: str) -> str:
    return get_awg31_params_from_text(Path(config_path).read_text(encoding="utf-8"))


def select_bot_awg_profile(
    profiles: list[dict], interfaces: dict
) -> tuple[int, str, str]:
    """Select the newest active DB profile that this bot can provision."""
    ordered = sorted(
        profiles or [],
        key=lambda item: int(item.get("id", 0) or 0),
        reverse=True,
    )
    for profile in ordered:
        try:
            port = int(profile.get("port"))
        except (TypeError, ValueError):
            continue
        params = (profile.get("config") or {}).get("awg_params")
        if port in interfaces and isinstance(params, str) and params.strip():
            name = str(profile.get("name") or f"profile_{profile.get('id')}")
            return port, params.strip(), name
    return STANDARD_AWG_PORT, STANDARD_AWG_PARAMS_TEXT, "standard"


def client_awg_address(client) -> str:
    """Use the immutable tunnel address in the config before legacy DB telemetry."""
    config_text = str(client.get("config") or "")
    if config_text:
        try:
            address = parse_awg_config(config_text)["interface"].get("Address", "")
            if address:
                return address.split("/", 1)[0].strip()
        except (KeyError, TypeError, ValueError, IndexError):
            pass
    return str(client.get("ip_address") or "").strip()


async def run_cmd(*args, input_data: str = None, timeout: int = 10, logger) -> tuple:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if input_data else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(input=input_data.encode() if input_data else None),
            timeout=timeout,
        )
        return proc.returncode, stdout.decode().strip(), stderr.decode().strip()
    except asyncio.TimeoutError:
        logger.warning("[KEYS] Команда превысила таймаут %ss", timeout)
        try:
            proc.kill()
        except Exception:
            pass
        return -1, "", "timeout"
    except Exception as exc:
        logger.error("[KEYS] Ошибка запуска внешней команды: %s", exc)
        return -1, "", str(exc)


def is_remote_server(server: dict | None) -> bool:
    return bool(server and server.get("ssh_key"))


def remote_ssh_args(server: dict, command: str) -> list[str]:
    """Build a strict-host-key SSH command for one catalog server."""
    required = ("ssh_host", "ssh_port", "ssh_user", "ssh_key", "known_hosts")
    if any(not server.get(name) for name in required):
        raise RuntimeError("remote AWG server has incomplete SSH settings")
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


def remote_awg_command(server: dict, awg_path: str, *args: str) -> list[str]:
    prefix = [] if str(server.get("ssh_user")) == "root" else ["sudo", "-n"]
    command = shlex.join([*prefix, awg_path, *(str(arg) for arg in args)])
    return remote_ssh_args(server, command)


def remote_privileged_command(server: dict, command: str) -> str:
    if str(server.get("ssh_user")) == "root":
        return command
    return shlex.join(["sudo", "-n", "sh", "-c", command])


async def _remote_run(server: dict, command: str, *, run, input_data: str = None):
    return await run(*remote_ssh_args(server, remote_privileged_command(server, command)), input_data=input_data)


async def _remote_read_file(server: dict, path: str, *, run) -> tuple[int, str, str]:
    return await _remote_run(server, f"cat -- {shlex.quote(path)}", run=run)


async def _remote_write_file(server: dict, path: str, content: str, *, run) -> tuple[int, str, str]:
    quoted_path = shlex.quote(path)
    command = (
        "tmp=$(mktemp); trap 'rm -f \"$tmp\"' EXIT; "
        f"cat > \"$tmp\"; chmod --reference={quoted_path} \"$tmp\"; "
        f"mv -- \"$tmp\" {quoted_path}"
    )
    return await _remote_run(server, command, run=run, input_data=content)


async def _remote_append_peer(server: dict, path: str, pubkey: str, ip: str, *, run):
    values = " ".join(
        shlex.quote(line)
        for line in ("", "[Peer]", f"PublicKey = {pubkey}", f"AllowedIPs = {ip}/32")
    )
    return await _remote_run(
        server,
        f"printf '%s\\n' {values} >> {shlex.quote(path)}",
        run=run,
    )


async def get_server_pubkey(
    interface: str, *, run, awg_path: str, server: dict | None = None
) -> str:
    command = (
        remote_awg_command(server, awg_path, "show", interface, "public-key")
        if is_remote_server(server)
        else ["sudo", "-n", awg_path, "show", interface, "public-key"]
    )
    rc, stdout, _ = await run(*command)
    if rc == 0 and stdout:
        return stdout
    if not is_remote_server(server):
        try:
            return await asyncio.to_thread(
                _read_text_stripped, "/etc/amnezia/amneziawg/server_pubkey.txt"
            )
        except FileNotFoundError:
            pass
    raise RuntimeError(f"не удалось получить server pubkey для {interface}")


async def get_server_endpoint(port: int, server: dict | None = None) -> str:
    if server and server.get("host"):
        return f"{server['host']}:{int(server.get('port', port))}"
    if port == STANDARD_AWG_PORT:
        return f"{STANDARD_AWG_ENDPOINT_HOST}:{port}"
    raise ValueError(f"не настроен канонический AWG endpoint для порта {port}")


async def get_standard_awg_runtime(*, run, awg_path: str):
    rc, server_pubkey, stderr = await run(
        "sudo", "-n", awg_path, "show", STANDARD_AWG_INTERFACE, "public-key"
    )
    if rc != 0 or not server_pubkey:
        raise RuntimeError(f"не удалось прочитать public key awg0: {stderr}")
    rc, output, stderr = await run(
        "sudo", "-n", awg_path, "show", STANDARD_AWG_INTERFACE
    )
    if rc != 0:
        raise RuntimeError(f"не удалось прочитать параметры awg0: {stderr}")
    parameter_names = {name.lower() for name in STANDARD_AWG_PARAMS}
    live_params: dict[str, int] = {}
    for line in output.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        if key.lower() in parameter_names:
            try:
                live_params[key.lower()] = int(value.strip())
            except ValueError:
                pass
    rc, output, stderr = await run(
        "sudo", "-n", awg_path, "show", STANDARD_AWG_INTERFACE, "allowed-ips"
    )
    if rc != 0:
        raise RuntimeError(f"не удалось прочитать peers awg0: {stderr}")
    peers = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            peers[parts[0]] = parts[1]
    return server_pubkey, live_params, peers


async def get_server_awg_runtime(
    server: dict, interface: str, *, run, awg_path: str
):
    command = (
        remote_awg_command(server, awg_path, "show", interface, "public-key")
        if is_remote_server(server)
        else ["sudo", "-n", awg_path, "show", interface, "public-key"]
    )
    rc, server_pubkey, stderr = await run(*command)
    if rc != 0 or not server_pubkey:
        raise RuntimeError(f"не удалось прочитать public key {interface}: {stderr}")
    command = (
        remote_awg_command(server, awg_path, "show", interface)
        if is_remote_server(server)
        else ["sudo", "-n", awg_path, "show", interface]
    )
    rc, output, stderr = await run(*command)
    if rc != 0:
        raise RuntimeError(f"не удалось прочитать параметры {interface}: {stderr}")
    parameter_names = {name.lower() for name in STANDARD_AWG_PARAMS}
    live_params: dict[str, int] = {}
    for line in output.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        if key.lower() in parameter_names:
            try:
                live_params[key.lower()] = int(value.strip())
            except ValueError:
                pass
    command = (
        remote_awg_command(server, awg_path, "show", interface, "allowed-ips")
        if is_remote_server(server)
        else ["sudo", "-n", awg_path, "show", interface, "allowed-ips"]
    )
    rc, output, stderr = await run(*command)
    if rc != 0:
        raise RuntimeError(f"не удалось прочитать пиры {interface}: {stderr}")
    peers = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            peers[parts[0]] = parts[1]
    return server_pubkey, live_params, peers


async def get_server_awg31_params(server: dict, *, run, awg_path: str) -> str:
    if not is_remote_server(server):
        return get_awg31_params(str(server["conf"]))
    rc, config_text, stderr = await _remote_read_file(server, str(server["conf"]), run=run)
    if rc != 0:
        raise RuntimeError(f"не удалось прочитать AWG 3.1 конфиг: {stderr}")
    return get_awg31_params_from_text(config_text)


async def validate_standard_awg_for_issue(
    config_text: str, client_pubkey: str, *, get_runtime
) -> None:
    server_pubkey, live_params, peers = await get_runtime()
    errors = standard_awg_validation_errors(
        config_text, server_pubkey, live_params, client_pubkey, peers
    )
    if errors:
        raise RuntimeError("AWG config validation failed: " + ", ".join(errors))


def config_to_vpn_key(
    cfg_text: str, srv_ip: str, port: int, description: str = "deytt"
) -> str:
    params = {}
    current_section = None
    for raw_line in cfg_text.split("\n"):
        line = raw_line.strip()
        if line == "[Interface]":
            current_section = "interface"
            continue
        if line == "[Peer]":
            current_section = "peer"
            continue
        if "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if current_section == "interface":
            field_names = {
                "PrivateKey": "client_privkey",
                "Address": "client_ip",
                "DNS": "dns",
                "MTU": "mtu",
            }
            if key in field_names:
                params[field_names[key]] = value
            elif key in (
                "Jc", "Jmin", "Jmax", "S1", "S2", "S3", "S4",
                "H1", "H2", "H3", "H4", "I1",
                "HeaderProtectionKey", "RandomTrailers", "DisableCookies",
            ):
                params[key.lower()] = value
        elif current_section == "peer":
            if key == "PublicKey":
                params["server_pubkey"] = value
            elif key == "Endpoint":
                if ":" in value:
                    params["host"], endpoint_port = value.rsplit(":", 1)
                    params["port"] = int(endpoint_port)
                else:
                    params["host"] = value
                    params["port"] = port
            elif key == "AllowedIPs":
                params["allowed_ips"] = value
            elif key == "PersistentKeepalive":
                params["persistent_keepalive"] = value

    dns_values = [value.strip() for value in params.get("dns", "1.1.1.1").split(",") if value.strip()]
    allowed_ips = [value.strip() for value in params.get("allowed_ips", "0.0.0.0/0").split(",") if value.strip()]
    inner_config = {
        "hostName": params.get("host", srv_ip),
        "port": params.get("port", port),
        "transport_proto": "udp",
        "client_priv_key": params.get("client_privkey", ""),
        "client_ip": params.get("client_ip", ""),
        "server_pub_key": params.get("server_pubkey", ""),
        "config": cfg_text.strip(),
        "dns1": dns_values[0] if dns_values else "1.1.1.1",
        "mtu": str(params.get("mtu", STANDARD_AWG_MTU)),
        "persistent_keep_alive": str(params.get("persistent_keepalive", "25")),
        "allowed_ips": allowed_ips,
    }
    for lower_name, config_name in (
        ("jc", "Jc"), ("jmin", "Jmin"), ("jmax", "Jmax"),
        ("s1", "S1"), ("s2", "S2"), ("s3", "S3"), ("s4", "S4"),
        ("h1", "H1"), ("h2", "H2"), ("h3", "H3"), ("h4", "H4"),
        ("i1", "I1"), ("headerprotectionkey", "HeaderProtectionKey"),
        ("randomtrailers", "RandomTrailers"), ("disablecookies", "DisableCookies"),
    ):
        if lower_name in params:
            inner_config[config_name] = str(params[lower_name])
    for header, value in STANDARD_AWG_RUNTIME_HEADERS.items():
        inner_config.setdefault(header, value)

    last_config = json.dumps(inner_config, separators=(",", ":"))
    vpn_config = {
        "containers": [{
            "container": "amnezia-awg",
            "awg": {
                "isThirdPartyConfig": True,
                "last_config": last_config,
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
    json_bytes = json.dumps(vpn_config, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(json_bytes, level=9)
    qt_compressed = len(json_bytes).to_bytes(4, byteorder="big") + compressed
    payload = base64.urlsafe_b64encode(qt_compressed).decode("utf-8").rstrip("=")
    return f"vpn://{payload}"


async def add_awg_peer(server: dict, pubkey: str, ip: str, *, deps) -> None:
    """Add one peer to a local or strictly verified remote AWG contour."""
    interface = str(server["interface"])
    conf_path = str(server["conf"])
    command = (
        remote_awg_command(
            server, deps.AWG_PATH, "set", interface, "peer", pubkey,
            "allowed-ips", f"{ip}/32",
        )
        if is_remote_server(server)
        else [
            "sudo", deps.AWG_PATH, "set", interface, "peer", pubkey,
            "allowed-ips", f"{ip}/32",
        ]
    )
    rc, _, stderr = await deps._run_cmd(*command)
    if rc != 0:
        raise RuntimeError(f"awg set peer failed: {stderr}")
    if is_remote_server(server):
        rc, _, stderr = await _remote_append_peer(
            server, conf_path, pubkey, ip, run=deps._run_cmd
        )
    else:
        try:
            async with _awg_config_lock(conf_path):
                await asyncio.to_thread(_append_peer_line, conf_path, pubkey, ip)
            rc, stderr = 0, ""
        except Exception as exc:
            rc, stderr = 1, str(exc)
    if rc != 0:
        rollback_command = (
            remote_awg_command(server, deps.AWG_PATH, "set", interface, "peer", pubkey, "remove")
            if is_remote_server(server)
            else ["sudo", deps.AWG_PATH, "set", interface, "peer", pubkey, "remove"]
        )
        await deps._run_cmd(*rollback_command)
        raise RuntimeError(f"не удалось сохранить конфиг AWG: {stderr}")


async def generate_awg_config(
    tg_id: int,
    port: int | None,
    username: str = "user",
    max_retries: int = 3,
    description: str = "deytt",
    client_type: str = "wireguard",
    awg31: bool = False,
    client_name: str | None = None,
    server: dict | None = None,
    *,
    deps,
):
    selected_profile = "explicit"
    awg_params = ""
    awg31_params = ""
    if server:
        port = int(server["port"])
    if awg31:
        port = port or getattr(deps, "AWG31_PORT", 51823)
        awg31_ports = set(getattr(deps, "AWG31_PORTS", {port}))
        if not server and port not in awg31_ports:
            raise RuntimeError("AmneziaWG 3.1 server is not in the configured catalog")
        iface_info = server or deps.AWG_INTERFACES.get(port)
        if not iface_info:
            raise RuntimeError("AmneziaWG 3.1 beta is not enabled")
        if server:
            awg31_params = await get_server_awg31_params(
                server, run=deps._run_cmd, awg_path=deps.AWG_PATH
            )
        else:
            awg31_params = await asyncio.to_thread(get_awg31_params, iface_info["conf"])
        selected_profile = "awg31"
    elif port is None:
        profiles = await deps.Database.get_profiles("amneziawg")
        port, awg_params, selected_profile = select_bot_awg_profile(
            profiles, deps.AWG_INTERFACES
        )
    else:
        awg_params = deps._get_awg_params(port)
    iface_info = server or deps.AWG_INTERFACES.get(port) or deps.AWG_INTERFACES.get(51820)
    if not iface_info:
        raise RuntimeError(f"не настроен AWG-интерфейс для порта {port}")
    subnet_base = iface_info["subnet_base"]
    interface = iface_info["interface"]
    last_error = None
    for attempt in range(max_retries):
        try:
            rc, private_key, stderr = await deps._run_cmd(deps.AWG_PATH, "genkey")
            if rc != 0:
                raise RuntimeError(f"awg genkey failed: {stderr}")
            rc, public_key, stderr = await deps._run_cmd(
                deps.AWG_PATH, "pubkey", input_data=private_key
            )
            if rc != 0:
                raise RuntimeError(f"awg pubkey failed: {stderr}")
            if not public_key or len(public_key) < 40:
                raise RuntimeError("invalid pubkey generated")
            if server:
                server_pubkey = await deps._get_server_pubkey(interface, server=server)
                endpoint = await deps._get_server_endpoint(port, server=server)
            else:
                server_pubkey = await deps._get_server_pubkey(interface)
                endpoint = await deps._get_server_endpoint(port)
            async with deps._ip_alloc_lock:
                rows = await deps.Database.fetch(
                    "SELECT config, ip_address FROM clients "
                    "WHERE type IN ('wireguard', 'wireguard31') AND is_active=1",
                )
                used_ips = {
                    address for row in rows
                    if (address := client_awg_address(row)).startswith(subnet_base)
                }
                ip = allocate_free_awg_ip(
                    used_ips,
                    subnet_cidr=iface_info.get("subnet_cidr"),
                    subnet_base=subnet_base,
                )
                if not ip:
                    raise RuntimeError("нет свободных ip-адресов")
                interface_params = awg31_params if awg31 else awg_params
                config = (
                    f"[Interface]\nPrivateKey = {private_key}\nAddress = {ip}/32\n"
                    f"DNS = 1.1.1.1\nMTU = {STANDARD_AWG_MTU}\n"
                    f"{interface_params}\n\n"
                    f"[Peer]\nPublicKey = {server_pubkey}\nEndpoint = {endpoint}\n"
                    "AllowedIPs = 0.0.0.0/0\nPersistentKeepalive = 25"
                )
                stored_client_name = client_name or (
                    f"{username}_awg31" if client_type == "wireguard31" else username
                )
                client_id = await deps.Database.create_client(
                    tg_id=tg_id,
                    name=stored_client_name,
                    client_type=client_type,
                    config=config,
                    pubkey=public_key,
                    ip=ip,
                )
                if client_id is None:
                    raise RuntimeError("не удалось сохранить AWG-клиента в базе данных")
            try:
                if hasattr(deps, "_add_awg_peer"):
                    await deps._add_awg_peer(server or iface_info, public_key, ip)
                else:
                    rc, _, stderr = await deps._run_cmd(
                        "sudo", deps.AWG_PATH, "set", interface, "peer", public_key,
                        "allowed-ips", f"{ip}/32",
                    )
                    if rc != 0:
                        raise RuntimeError(f"awg set peer failed: {stderr}")
                    async with _awg_config_lock(iface_info["conf"]):
                        await asyncio.to_thread(_append_peer_line, iface_info["conf"], public_key, ip)
                if awg31:
                    errors = awg31_validation_errors(config)
                    if errors:
                        raise RuntimeError("AWG 3.1 config validation failed: " + ", ".join(errors))
                elif port == STANDARD_AWG_PORT:
                    await deps._validate_standard_awg_for_issue(
                        config, public_key, server=server
                    )
            except Exception:
                await deps.Database.deactivate_client(client_id)
                await deps._remove_awg_peer_from_server(
                    public_key, port=port, server=server or iface_info
                )
                raise
            deps.logger.info(
                "[KEYS] AWG конфиг успешно создан для tg_id=%s, profile=%s, port=%s, ip=%s",
                tg_id, selected_profile, port, ip,
            )
            return config, public_key, ip
        except Exception as exc:
            last_error = exc
            deps.logger.warning(
                "[KEYS] Попытка %s/%s не удалась: %s", attempt + 1, max_retries, exc
            )
            if attempt < max_retries - 1:
                await deps.asyncio.sleep(1)
    deps.logger.error("[KEYS] Все попытки генерации AWG не удались: %s", last_error)
    raise last_error


async def remove_awg_peer(
    pubkey: str, port: int = 51820, *, server: dict | None = None, deps
) -> bool:
    iface_info = server or (
        deps.AWG_INTERFACES.get(port)
        or getattr(deps, "AWG_LEGACY_INTERFACES", {}).get(port)
        or deps.AWG_INTERFACES[51820]
    )
    interface = iface_info["interface"]
    remote = is_remote_server(server)
    original = None
    allowed_ips = None
    runtime_removed = False
    try:
        if remote:
            rc, original, stderr = await _remote_read_file(
                server, str(iface_info["conf"]), run=deps._run_cmd
            )
            if rc != 0:
                raise RuntimeError(stderr or "remote AWG config read failed")
            new_lines, allowed_ips = _without_peer_block(
                original.splitlines(keepends=True), pubkey
            )
            command = remote_awg_command(
                server, deps.AWG_PATH, "set", interface, "peer", pubkey, "remove"
            )
            rc, _, stderr = await deps._run_cmd(*command)
            if rc != 0:
                deps.logger.warning("[KEYS] Не удалось удалить AWG-пир с %s: %s", interface, stderr)
                return False
            runtime_removed = True
            updated = "".join(new_lines)
            if updated != original:
                rc, _, stderr = await _remote_write_file(
                    server, str(iface_info["conf"]), updated, run=deps._run_cmd
                )
                if rc != 0:
                    raise RuntimeError(stderr or "remote AWG config write failed")
        else:
            conf_path = Path(iface_info["conf"])
            async with _awg_config_lock(conf_path):
                original = await asyncio.to_thread(conf_path.read_text, encoding="utf-8")
                new_lines, allowed_ips = _without_peer_block(
                    original.splitlines(keepends=True), pubkey
                )
                command = ["sudo", deps.AWG_PATH, "set", interface, "peer", pubkey, "remove"]
                rc, _, stderr = await deps._run_cmd(*command)
                if rc != 0:
                    deps.logger.warning("[KEYS] Не удалось удалить AWG-пир с %s: %s", interface, stderr)
                    return False
                runtime_removed = True
                updated = "".join(new_lines)
                if updated != original:
                    await asyncio.to_thread(_replace_config_atomically, conf_path, updated)
        deps.logger.info("[KEYS] AWG-пир удалён из runtime и %s", interface)
        return True
    except Exception as exc:
        if runtime_removed and allowed_ips:
            try:
                command = (
                    remote_awg_command(
                        server, deps.AWG_PATH, "set", interface, "peer", pubkey,
                        "allowed-ips", allowed_ips,
                    )
                    if remote
                    else [
                        "sudo", deps.AWG_PATH, "set", interface, "peer", pubkey,
                        "allowed-ips", allowed_ips,
                    ]
                )
                await deps._run_cmd(*command)
            except Exception as rollback_error:
                deps.logger.critical(
                    "[KEYS] Не удалось вернуть AWG-пир после ошибки конфига: %s",
                    rollback_error,
                )
        deps.logger.warning("[KEYS] Не удалось удалить AWG-пир с %s: %s", interface, exc)
    return False


def _without_peer_block(lines: list[str], pubkey: str) -> tuple[list[str], str | None]:
    """Remove one peer block and return its AllowedIPs for runtime rollback."""
    result: list[str] = []
    allowed_ips = None
    index = 0
    while index < len(lines):
        if lines[index].strip() != "[Peer]":
            result.append(lines[index])
            index += 1
            continue
        block_end = index + 1
        while block_end < len(lines) and not lines[block_end].strip().startswith("["):
            block_end += 1
        block = lines[index:block_end]
        block_pubkey = None
        block_allowed_ips = None
        for line in block:
            key, separator, value = line.partition("=")
            if not separator:
                continue
            if key.strip().lower() == "publickey":
                block_pubkey = value.strip()
            elif key.strip().lower() == "allowedips":
                block_allowed_ips = value.strip()
        if block_pubkey == pubkey:
            allowed_ips = block_allowed_ips
        else:
            result.extend(block)
        index = block_end
    return result, allowed_ips


def _replace_config_atomically(path: Path, content: str) -> None:
    """Replace an AWG config without exposing a partially written file."""
    mode = path.stat().st_mode & 0o777
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


async def remove_all_user_awg_peers(tg_id: int, *, deps) -> None:
    failures = []
    clients = await deps.Database.get_user_clients(tg_id)
    for client in clients:
        if client["type"] not in ("wireguard", "wireguard31") or not client.get("client_pubkey"):
            continue
        ip = client_awg_address(client)
        host, port = deps._awg_endpoint(client.get("config", ""))
        if not port:
            port = (
                51823 if ip.startswith("10.8.3.")
                else 51821 if ip.startswith("10.8.1.")
                else 51822 if ip.startswith("10.8.2.")
                else 51820
            )
        if not await deps._remove_awg_peer_from_server(
            client["client_pubkey"], port, host=host
        ):
            failures.append(client["client_pubkey"][:8])
    if failures:
        raise RuntimeError(
            "не удалось удалить AWG-пиры: " + ", ".join(failures)
        )
