#!/usr/bin/env python3
"""Outbound-only reachability probe for a laptop without a public address."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import re
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import Request, urlopen

DEFAULT_CONFIG = Path.home() / ".config" / "deytt-external-probe" / "probe.env"
MAX_CONCURRENT_PROBES = 6
# A slow tunnel must not delay reporting another target's completed check.
PARTIAL_REPORT_SIZE = 1
MAX_SUBSCRIPTION_ATTEMPTS = 2
SUBSCRIPTION_RETRY_DELAY_SECONDS = 0.25
TUNNEL_START_FAILURE = "не удалось установить туннель"
TUNNEL_HTTPS_FAILURE = "туннель установлен, внешняя проверка HTTPS не прошла"
AWG_PROBE_HELPER = "/usr/local/libexec/deytt-external-probe-awg"
AWG_TARGET_ID = re.compile(r"^awg(?:15|31)-[a-z0-9][a-z0-9._:-]{0,80}$")
_LEASED_LOCAL_PORTS: set[int] = set()
_LOCAL_PORT_LOCK = threading.Lock()


def probe_worker_count(target_count: int) -> int:
    """Bound local tunnel clients so concurrent probes do not self-starve."""
    return min(MAX_CONCURRENT_PROBES, max(1, target_count))


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def request_json(
    url: str, token: str, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = (
        None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
    )
    request = Request(url, data=data, method="POST" if data is not None else "GET")
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for attempt, delay in enumerate((0.0, 0.8, 1.8)):
        if delay:
            time.sleep(delay)
        try:
            with urlopen(
                request, timeout=10, context=ssl.create_default_context()
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError:
            raise
        except (OSError, URLError):
            if attempt == 2:
                raise


def request_text(url: str) -> str:
    request = Request(url, headers={"Accept": "text/plain"})
    for attempt, delay in enumerate((0.0, 0.8, 1.8)):
        if delay:
            time.sleep(delay)
        try:
            with urlopen(
                request, timeout=15, context=ssl.create_default_context()
            ) as response:
                return response.read().decode("utf-8")
        except HTTPError:
            raise
        except (OSError, URLError):
            if attempt == 2:
                raise


def _result(
    target: dict[str, Any], status: str, started: float, detail: str
) -> dict[str, Any]:
    return {
        "id": target["id"],
        "status": status,
        "latency_ms": round((time.monotonic() - started) * 1000)
        if status != "error"
        else None,
        "detail": detail,
    }


def _connect_socket(target: dict[str, Any]) -> socket.socket:
    """Try every resolved address so an unusable IPv6 route cannot hide IPv4."""
    errors: list[OSError] = []
    for family, socktype, protocol, _, sockaddr in socket.getaddrinfo(
        target["host"], target["port"], type=socket.SOCK_STREAM
    ):
        sock = socket.socket(family, socktype, protocol)
        sock.settimeout(3)
        try:
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            errors.append(exc)
            sock.close()
    if any(isinstance(exc, TimeoutError) for exc in errors):
        raise TimeoutError("all resolved addresses timed out")
    if errors:
        raise errors[-1]
    raise OSError("no resolved addresses")


def _tls_handshake(target: dict[str, Any], context: ssl.SSLContext) -> None:
    with (
        _connect_socket(target) as sock,
        context.wrap_socket(sock, server_hostname=target["host"]),
    ):
        pass


def probe_tcp(target: dict[str, Any], *, tls: bool) -> dict[str, Any]:
    started = time.monotonic()
    try:
        if not tls:
            with _connect_socket(target):
                pass
            return _result(target, "ok", started, "TCP listener ответил")
        _tls_handshake(target, ssl.create_default_context())
        return _result(target, "ok", started, "TCP/TLS listener ответил")
    except ssl.SSLCertVerificationError:
        try:
            _tls_handshake(target, ssl._create_unverified_context())
        except (OSError, ssl.SSLError) as exc:
            return _result(target, "error", started, type(exc).__name__)
        return _result(
            target,
            "warning",
            started,
            "TCP/TLS listener ответил; имя сертификата не совпало",
        )
    except (OSError, ssl.SSLError) as exc:
        return _result(target, "error", started, type(exc).__name__)


def probe_quic_version(target: dict[str, Any]) -> dict[str, Any]:
    """Use QUIC Version Negotiation only as positive, not negative, evidence."""
    started = time.monotonic()
    dcid, scid = os.urandom(8), os.urandom(8)
    packet = (
        b"\xc0"
        + struct.pack("!I", 0x0A0A0A0A)
        + bytes([len(dcid)])
        + dcid
        + bytes([len(scid)])
        + scid
    )
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(3)
            sock.connect((target["host"], target["port"]))
            sock.send(packet)
            response = sock.recv(2048)
        if len(response) < 6 or response[1:5] != b"\x00\x00\x00\x00":
            raise OSError("unexpected QUIC response")
        return _result(target, "ok", started, "QUIC listener ответил")
    except TimeoutError:
        return _result(
            target,
            "warning",
            started,
            "QUIC не подтвердился: Version Negotiation не обязателен",
        )
    except OSError as exc:
        if exc.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN}:
            return _result(target, "error", started, "нет маршрута до сети")
        return _result(
            target,
            "warning",
            started,
            "QUIC не подтвердился: ответ не является Version Negotiation",
        )


def parse_subscription(text: str) -> dict[str, str]:
    """Index published URIs by their display name without retaining secrets."""
    profiles: dict[str, str] = {}
    for line in text.splitlines():
        uri = line.strip()
        if not uri or uri.startswith("#"):
            continue
        parsed = urlsplit(uri)
        if parsed.scheme not in {"vless", "trojan", "hy2", "hysteria2", "tuic"}:
            continue
        profile = unquote(parsed.fragment).strip()
        if not profile or profile in profiles:
            raise ValueError("subscription contains a missing or duplicate profile")
        profiles[profile] = uri
    if not profiles:
        raise ValueError("subscription contains no supported URIs")
    return profiles


def _vless_route_scope(profile: str) -> str | None:
    if "автоподбор" in profile.casefold():
        return "auto"
    match = re.search(r"\]\s+([a-z]{2})\s+•", profile, re.IGNORECASE)
    return match.group(1).lower() if match else None


def subscription_uri_for_target(
    target: dict[str, Any], profiles: dict[str, str]
) -> str | None:
    profile = str(target.get("profile", ""))
    if uri := profiles.get(profile):
        return uri

    target_id = str(target.get("id", ""))
    if not re.fullmatch(r"(?:auto|primary|edge-\d+)-vless", target_id):
        return None
    if target_id == "auto-vless":
        scope = "auto"
    else:
        scope = _vless_route_scope(profile)
        if scope is None:
            return None

    matches = [
        uri
        for name, uri in profiles.items()
        if urlsplit(uri).scheme == "vless"
        and _vless_route_scope(name) == scope
    ]
    return matches[0] if len(matches) == 1 else None


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextlib.contextmanager
def _leased_local_port():
    """Keep concurrent temporary clients from selecting the same SOCKS port."""
    with _LOCAL_PORT_LOCK:
        for _ in range(100):
            port = _free_local_port()
            if port not in _LEASED_LOCAL_PORTS:
                _LEASED_LOCAL_PORTS.add(port)
                break
        else:
            raise RuntimeError("no unique local probe port available")
    try:
        yield port
    finally:
        with _LOCAL_PORT_LOCK:
            _LEASED_LOCAL_PORTS.discard(port)


def _xray_config(parsed, local_port: int) -> dict[str, Any]:
    query = parse_qs(parsed.query)
    host = parsed.hostname
    port = parsed.port or 443
    if not host or not parsed.username:
        raise ValueError("URI has no endpoint or credential")
    user = unquote(parsed.username)
    network = query.get("type", ["tcp"])[0]
    security = query.get("security", ["none"])[0]
    stream: dict[str, Any] = {"network": network, "security": security}
    server_name = query.get("sni", [host])[0]
    if security == "tls":
        stream["tlsSettings"] = {
            "serverName": server_name,
            "fingerprint": query.get("fp", ["chrome"])[0],
        }
        if query.get("alpn"):
            stream["tlsSettings"]["alpn"] = query["alpn"][0].split(",")
    elif security == "reality":
        public_key = query.get("pbk", [""])[0]
        if not public_key:
            raise ValueError("Reality URI has no public key")
        stream["realitySettings"] = {
            "serverName": server_name,
            "publicKey": public_key,
            "shortId": query.get("sid", [""])[0],
            "fingerprint": query.get("fp", ["chrome"])[0],
        }
    if network == "xhttp":
        stream["xhttpSettings"] = {
            "path": query.get("path", ["/"])[0],
            "mode": query.get("mode", ["auto"])[0],
        }
    elif network == "ws":
        stream["wsSettings"] = {
            "path": query.get("path", ["/"])[0],
            "headers": {"Host": query.get("host", [host])[0]},
        }
    user_settings = {"id": user, "encryption": "none"}
    if query.get("flow"):
        user_settings["flow"] = query["flow"][0]
    return {
        "log": {"loglevel": "error"},
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": local_port,
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": False},
            }
        ],
        "outbounds": [
            {
                "protocol": "vless",
                "settings": {
                    "vnext": [
                        {"address": host, "port": port, "users": [user_settings]}
                    ]
                },
                "streamSettings": stream,
            }
        ],
    }


def _trojan_config(parsed, local_port: int) -> dict[str, Any]:
    query = parse_qs(parsed.query)
    host = parsed.hostname
    port = parsed.port or 443
    if not host or not parsed.username:
        raise ValueError("URI has no endpoint or credential")
    stream: dict[str, Any] = {
        "network": query.get("type", ["ws"])[0],
        "security": query.get("security", ["tls"])[0],
        "tlsSettings": {
            "serverName": query.get("sni", [host])[0],
            "fingerprint": query.get("fp", ["chrome"])[0],
        },
    }
    if query.get("alpn"):
        stream["tlsSettings"]["alpn"] = query["alpn"][0].split(",")
    if stream["network"] == "ws":
        stream["wsSettings"] = {
            "path": query.get("path", ["/"])[0],
            "headers": {"Host": query.get("host", [host])[0]},
        }
    return {
        "log": {"loglevel": "error"},
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": local_port,
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": False},
            }
        ],
        "outbounds": [
            {
                "protocol": "trojan",
                "settings": {
                    "servers": [
                        {
                            "address": host,
                            "port": port,
                            "password": unquote(parsed.username),
                        }
                    ]
                },
                "streamSettings": stream,
            }
        ],
    }


def _hysteria_config(parsed, local_port: int) -> dict[str, Any]:
    query = parse_qs(parsed.query)
    host = parsed.hostname
    port = parsed.port or 443
    if not host or not parsed.username:
        raise ValueError("URI has no endpoint or credential")
    ports = query.get("port", [str(port)])[0]
    if not re.fullmatch(r"[0-9]{1,5}(?:-[0-9]{1,5})?(?:,[0-9]{1,5}(?:-[0-9]{1,5})?)*", ports):
        raise ValueError("invalid Hysteria port specification")
    for item in ports.split(","):
        first, _, last = item.partition("-")
        if not 1 <= int(first) <= int(last or first) <= 65535:
            raise ValueError("invalid Hysteria port range")
    address = f"[{host}]" if ":" in host else host
    config: dict[str, Any] = {
        "server": f"{address}:{ports}",
        "auth": unquote(parsed.username),
        "tls": {
            "sni": query.get("sni", [host])[0],
            "insecure": query.get("insecure", ["0"])[0] == "1",
        },
        "socks5": {"listen": f"127.0.0.1:{local_port}", "disableUDP": True},
    }
    if query.get("pinSHA256"):
        config["tls"]["pinSHA256"] = query["pinSHA256"][0]
    if query.get("obfs") and query.get("obfs-password"):
        config["obfs"] = {
            "type": query["obfs"][0],
            "salamander": {"password": query["obfs-password"][0]},
        }
    if "-" in ports or "," in ports:
        hop_interval = int(query.get("mportHopInt", ["30"])[0])
        if hop_interval < 5:
            raise ValueError("invalid Hysteria hop interval")
        config["transport"] = {
            "type": "udp",
            "udp": {"hopInterval": f"{hop_interval}s"},
        }
    return config


def _tuic_config(parsed, local_port: int) -> dict[str, Any]:
    query = parse_qs(parsed.query)
    host = parsed.hostname
    port = parsed.port or 443
    if not host or not parsed.username or not parsed.password:
        raise ValueError("TUIC URI has no endpoint or credentials")
    outbound: dict[str, Any] = {
        "type": "tuic",
        "tag": "external-probe",
        "server": host,
        "server_port": port,
        "uuid": unquote(parsed.username),
        "password": unquote(parsed.password),
        "congestion_control": query.get("congestion_control", ["bbr"])[0],
        "udp_relay_mode": query.get("udp_relay_mode", ["native"])[0],
        "zero_rtt_handshake": query.get("zero_rtt_handshake", ["0"])[0] == "1",
        "heartbeat": query.get("heartbeat", ["10s"])[0],
        "tls": {
            "enabled": True,
            "server_name": query.get("sni", [host])[0],
            "alpn": query.get("alpn", ["h3"])[0].split(","),
        },
    }
    if query.get("initial_packet_size"):
        try:
            outbound["initial_packet_size"] = int(query["initial_packet_size"][0])
        except ValueError as exc:
            raise ValueError("invalid TUIC initial packet size") from exc
    if query.get("disable_path_mtu_discovery"):
        outbound["disable_path_mtu_discovery"] = (
            query["disable_path_mtu_discovery"][0] == "1"
        )
    return {
        "log": {"level": "error"},
        "inbounds": [
            {
                "type": "socks",
                "tag": "local-socks",
                "listen": "127.0.0.1",
                "listen_port": local_port,
            }
        ],
        "outbounds": [outbound],
        "route": {"final": "external-probe"},
    }


def _uri_client(parsed, local_port: int) -> tuple[str, dict[str, Any]]:
    if parsed.scheme == "vless":
        return "xray", _xray_config(parsed, local_port)
    if parsed.scheme == "trojan":
        return "xray", _trojan_config(parsed, local_port)
    if parsed.scheme in {"hy2", "hysteria2"}:
        return "hysteria", _hysteria_config(parsed, local_port)
    if parsed.scheme == "tuic":
        return "sing-box", _tuic_config(parsed, local_port)
    raise ValueError("unsupported subscription URI")


def _binary_path(name: str) -> str:
    configured = os.environ.get(f"{name.upper().replace('-', '_')}_BIN", "").strip()
    if configured:
        return configured
    bundled = Path(__file__).resolve().parent / "bin" / name
    return str(bundled if bundled.exists() else shutil.which(name) or name)


def _wait_proxy(proc: subprocess.Popen, port: int) -> None:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("protocol client exited before listening")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError("protocol client did not open local proxy")


def _external_https(port: int) -> str:
    environment = os.environ.copy()
    for key in list(environment):
        if "proxy" in key.lower():
            environment.pop(key, None)
    for canary in (
        "https://www.gstatic.com/generate_204",
        "https://cp.cloudflare.com/generate_204",
    ):
        try:
            completed = subprocess.run(
                [
                    "curl",
                    "--silent",
                    "--show-error",
                    "--output",
                    "/dev/null",
                    "--write-out",
                    "%{http_code}",
                    "--socks5-hostname",
                    f"127.0.0.1:{port}",
                    "--connect-timeout",
                    "5",
                    "--max-time",
                    "10",
                    canary,
                ],
                capture_output=True,
                text=True,
                timeout=12,
                env=environment,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        status = completed.stdout.strip()
        if completed.returncode == 0 and status.startswith("2"):
            return status
    raise RuntimeError("external HTTPS request failed")


def probe_subscription_target(
    target: dict[str, Any], uri: str | None
) -> dict[str, Any]:
    started = time.monotonic()
    if not uri:
        return _result(target, "error", started, "профиль отсутствует в подписке")
    for attempt in range(MAX_SUBSCRIPTION_ATTEMPTS):
        with _leased_local_port() as local_port:
            config_path: Path | None = None
            proc: subprocess.Popen | None = None
            binary_name = ""
            failure_detail = TUNNEL_START_FAILURE
            try:
                parsed = urlsplit(uri)
                binary_name, config = _uri_client(parsed, local_port)
                binary = _binary_path(binary_name)
                if not Path(binary).exists() and not shutil.which(binary):
                    raise FileNotFoundError(binary_name)
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".json", prefix="probe-", delete=False
                ) as handle:
                    json.dump(config, handle, ensure_ascii=False, separators=(",", ":"))
                    config_path = Path(handle.name)
                config_path.chmod(0o600)
                proc = subprocess.Popen(
                    [
                        binary,
                        "run" if binary_name in {"xray", "sing-box"} else "client",
                        "-c",
                        str(config_path),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                _wait_proxy(proc, local_port)
                failure_detail = TUNNEL_HTTPS_FAILURE
                status = _external_https(local_port)
                return _result(
                    target,
                    "ok",
                    started,
                    f"{target.get('protocol', 'VPN')}: туннель + HTTPS {status}",
                )
            except FileNotFoundError:
                name = "Sing-box" if binary_name == "sing-box" else "VPN client"
                return _result(target, "error", started, f"{name} is unavailable")
            except ValueError:
                return _result(target, "error", started, "invalid protocol profile")
            except (OSError, RuntimeError, TimeoutError) as exc:
                if attempt + 1 >= MAX_SUBSCRIPTION_ATTEMPTS:
                    detail = (
                        failure_detail
                        if isinstance(exc, (RuntimeError, TimeoutError))
                        else (str(exc).strip() or type(exc).__name__)
                    )
                    return _result(target, "error", started, detail)
                time.sleep(SUBSCRIPTION_RETRY_DELAY_SECONDS)
            finally:
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                if config_path is not None:
                    config_path.unlink(missing_ok=True)


AWG_HELPER_TIMEOUT_SECONDS = 30
# Хелперы делят подсеть veth и правила firewall хоста — параллельные
# AWG-пробы сталкиваются, поэтому сериализуем их на стороне агента.
_AWG_PROBE_LOCK = threading.Lock()


def probe_awg_target(target: dict[str, Any]) -> dict[str, Any]:
    """End-to-end AWG check via the root helper; honest about missing pieces.

    The helper owns the network namespace lifecycle; the agent only validates
    the allowlisted target id and relays its single JSON answer. Missing
    helper, profile, or client must stay visibly unavailable — never green.
    """
    started = time.monotonic()
    target_id = str(target.get("id", ""))
    if not AWG_TARGET_ID.fullmatch(target_id):
        return _result(target, "error", started, "invalid AWG profile")
    if not Path(AWG_PROBE_HELPER).exists():
        return _result(target, "error", started, "AWG helper is not installed")
    # sudo недоступен из user-служб systemd с user-namespace (setuid бит
    # игнорируется) — агент под root зовёт хелпер напрямую.
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        command = [AWG_PROBE_HELPER, target_id]
    else:
        command = ["sudo", "-n", AWG_PROBE_HELPER, target_id]
    try:
        with _AWG_PROBE_LOCK:
            # Время ожидания общей AWG-сети не является задержкой маршрута.
            started = time.monotonic()
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=AWG_HELPER_TIMEOUT_SECONDS,
                check=False,
            )
    except subprocess.TimeoutExpired:
        return _result(target, "error", started, "AWG helper did not finish")
    except OSError:
        return _result(target, "error", started, "AWG helper is not installed")
    if completed.returncode != 0:
        # Stderr may name profile paths; it never reaches labels or logs.
        return _result(target, "error", started, "AWG check failed")
    lines = completed.stdout.strip().splitlines()
    try:
        answer = json.loads(lines[-1]) if lines else {}
        status = answer.get("status")
        detail = str(answer.get("detail", "")).strip()[:120]
        if status not in {"ok", "warning", "error"} or not detail:
            raise ValueError("helper answer is malformed")
    except ValueError:
        return _result(target, "error", started, "AWG helper answer is invalid")
    if status == "error":
        return _result(target, "error", started, detail)
    return _result(target, status, started, detail)


def probe_target(target: dict[str, Any], uri: str | None = None) -> dict[str, Any]:
    if target.get("kind") == "awg":
        return probe_awg_target(target)
    if target.get("kind") == "subscription":
        return probe_subscription_target(target, uri)
    if target.get("kind") == "tcp":
        return probe_tcp(target, tls=False)
    if target.get("kind") == "tcp_tls":
        return probe_tcp(target, tls=True)
    if target.get("kind") == "quic_version":
        return probe_quic_version(target)
    return {
        "id": target.get("id", "unknown"),
        "status": "error",
        "latency_ms": None,
        "detail": "unsupported target kind",
    }


def report_probe_batch(
    base_url: str,
    token: str,
    agent_id: str,
    sequence: int,
    results: list[dict[str, Any]],
) -> int:
    """Submit a completed partial batch without delaying other targets."""
    if not results:
        return sequence
    sequence += 1
    try:
        request_json(
            base_url + "/report",
            token,
            {"agent_id": agent_id, "sequence": sequence, "results": results},
        )
    except HTTPError as exc:
        print(f"report failed: HTTP {exc.code}", file=sys.stderr)
    except (URLError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"report failed: {type(exc).__name__}", file=sys.stderr)
    return sequence


def main() -> int:
    config_path = (
        Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else DEFAULT_CONFIG
    )
    config = load_env(config_path)
    base_url, token = (
        config.get("PROBE_BASE_URL", "").rstrip("/"),
        config.get("PROBE_TOKEN", ""),
    )
    configured_agent_id = config.get("PROBE_AGENT_ID", socket.gethostname())
    # A restarted laptop must not reuse the previous process sequence.
    agent_id = f"{configured_agent_id}-{uuid.uuid4().hex[:12]}"[:80]
    interval = max(1.0, float(config.get("PROBE_INTERVAL_SECONDS", "1")))
    config_refresh_interval = 15.0
    if not base_url or not token:
        raise SystemExit("PROBE_BASE_URL and PROBE_TOKEN are required")

    sequence, targets, profiles, subscription_url, refresh_at = 0, [], {}, "", 0.0
    while True:
        now = time.monotonic()
        if now >= refresh_at:
            try:
                config_payload = request_json(base_url + "/config", token)
                targets = config_payload.get("targets", [])
                subscription_url = str(config_payload.get("subscription_url", ""))
                if not subscription_url:
                    raise ValueError("subscription URL missing")
                try:
                    remote_interval = float(config_payload.get("interval_seconds", interval))
                    if 1.0 <= remote_interval <= 60.0:
                        interval = remote_interval
                except (TypeError, ValueError):
                    pass
                try:
                    remote_refresh = float(config_payload.get("config_refresh_seconds", 15))
                    if 5.0 <= remote_refresh <= 300.0:
                        config_refresh_interval = remote_refresh
                except (TypeError, ValueError):
                    pass
                profiles = parse_subscription(request_text(subscription_url))
                refresh_at = now + config_refresh_interval
            except HTTPError as exc:
                print(f"config refresh failed: HTTP {exc.code}", file=sys.stderr)
                refresh_at = now + 10
            except (URLError, OSError, ValueError, json.JSONDecodeError) as exc:
                print(f"config refresh failed: {type(exc).__name__}", file=sys.stderr)
                refresh_at = now + 10
        if targets and profiles:
            started = time.monotonic()
            completed_results: list[dict[str, Any]] = []
            with ThreadPoolExecutor(
                max_workers=probe_worker_count(len(targets))
            ) as executor:
                futures = [
                    executor.submit(
                        probe_target, target, subscription_uri_for_target(target, profiles)
                    )
                    for target in targets
                ]
                for future in as_completed(futures):
                    completed_results.append(future.result())
                    if len(completed_results) >= PARTIAL_REPORT_SIZE:
                        sequence = report_probe_batch(
                            base_url, token, agent_id, sequence, completed_results
                        )
                        completed_results = []
            sequence = report_probe_batch(
                base_url, token, agent_id, sequence, completed_results
            )
            time.sleep(max(0, interval - (time.monotonic() - started)))
        else:
            time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
