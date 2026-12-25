"""Allow-listed, bounded service checks for registered VPN nodes."""

from __future__ import annotations

import subprocess
from typing import Any

import paramiko

from app.edge_registry import load_registry
from app.server_provisioning import ExpectedHostKeyPolicy


SERVICE_UNITS = {
    "xray": ("Xray", "xray.service"),
    "nginx": ("Nginx", "nginx.service"),
    "awg": ("AmneziaWG", "wg-quick@awg0.service"),
    "hysteria": ("Hysteria 2", "hysteria-server@apple_proxy.service"),
}


def service_catalog() -> list[dict[str, str]]:
    return [
        {"id": service_id, "label": label, "unit": unit}
        for service_id, (label, unit) in SERVICE_UNITS.items()
    ]


def _registry_node(server: dict[str, Any]) -> dict[str, Any] | None:
    domain = str(server.get("domain") or "").lower()
    host = str(server.get("ssh_host") or server.get("host") or "").lower()
    for node in load_registry():
        if str(node.get("domain") or "").lower() in {domain, host}:
            return node
    return None


def _service_result(service_id: str, state: str, detail: str = "") -> dict[str, str]:
    label, unit = SERVICE_UNITS[service_id]
    return {
        "id": service_id,
        "label": label,
        "unit": unit,
        "status": state,
        "detail": detail,
    }


def _local_service_status(service_id: str) -> dict[str, str]:
    _, unit = SERVICE_UNITS[service_id]
    try:
        result = subprocess.run(
            ["systemctl", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        state = result.stdout.strip() or "unknown"
        return _service_result(
            service_id,
            state if state in {"active", "inactive", "failed"} else "unknown",
        )
    except (OSError, subprocess.SubprocessError):
        return _service_result(service_id, "unknown", "проверка недоступна")


def _connect(server: dict[str, Any], node: dict[str, Any]) -> paramiko.SSHClient:
    key_path = str(node.get("ssh_key") or "")
    if not key_path:
        raise RuntimeError("SSH-ключ узла не зарегистрирован")
    client = paramiko.SSHClient()
    fingerprint = str(server.get("ssh_fingerprint") or "")
    client.set_missing_host_key_policy(
        ExpectedHostKeyPolicy(fingerprint) if fingerprint else paramiko.RejectPolicy()
    )
    client.connect(
        str(server.get("ssh_host") or server.get("host")),
        port=int(server.get("ssh_port") or 22),
        username=str(server.get("ssh_user") or node.get("ssh_user") or "root"),
        key_filename=key_path,
        timeout=8,
        auth_timeout=8,
        allow_agent=False,
        look_for_keys=False,
    )
    return client


def _remote_service_status(
    server: dict[str, Any], node: dict[str, Any]
) -> list[dict[str, str]]:
    client = _connect(server, node)
    try:
        result: list[dict[str, str]] = []
        for service_id, (_, unit) in SERVICE_UNITS.items():
            # unit is selected exclusively from the module-level allowlist.
            _, stdout, _ = client.exec_command(f"systemctl is-active {unit}", timeout=5)  # nosec B601
            stdout.channel.recv_exit_status()
            state = stdout.read().decode("utf-8", "replace").strip()
            result.append(
                _service_result(
                    service_id,
                    state if state in {"active", "inactive", "failed"} else "unknown",
                )
            )
        return result
    finally:
        client.close()


def inspect_services(server: dict[str, Any]) -> dict[str, Any]:
    """Inspect only known units; return a safe result suitable for JSON."""
    node = _registry_node(server)
    if not node:
        return {
            "mode": "unconfigured",
            "services": [
                _service_result(service_id, "unknown", "SSH-контроль узла не настроен")
                for service_id in SERVICE_UNITS
            ],
        }
    try:
        return {"mode": "ssh", "services": _remote_service_status(server, node)}
    except Exception:
        return {
            "mode": "ssh",
            "services": [
                _service_result(service_id, "unknown", "узел не отвечает на проверку")
                for service_id in SERVICE_UNITS
            ],
        }


def restart_service(server: dict[str, Any], service_id: str) -> dict[str, Any]:
    """Restart one allow-listed unit on one registered node."""
    if service_id not in SERVICE_UNITS:
        raise ValueError("неизвестный сервис")
    node = _registry_node(server)
    if not node:
        raise RuntimeError("для этого узла не настроен SSH-контроль")
    client = _connect(server, node)
    try:
        _, unit = SERVICE_UNITS[service_id]
        command = f"systemctl restart {unit} && systemctl is-active {unit}"
        # unit is selected exclusively from the module-level allowlist.
        _, stdout, stderr = client.exec_command(command, timeout=20)  # nosec B601
        status = stdout.channel.recv_exit_status()
        output = stdout.read().decode("utf-8", "replace").strip()
        if status != 0 or output != "active":
            raise RuntimeError("сервис не подтвердил перезапуск")
        return {
            "service": service_id,
            "status": "active",
            "message": f"{SERVICE_UNITS[service_id][0]} перезапущен",
        }
    finally:
        client.close()


def server_fingerprint_matches(server: dict[str, Any], node: dict[str, Any]) -> bool:
    """Small testable helper kept separate from service control."""
    return bool(server.get("ssh_fingerprint")) and server[
        "ssh_fingerprint"
    ] == node.get("ssh_fingerprint")


def open_server_ssh(server: dict[str, Any]) -> paramiko.SSHClient:
    """Публичный вход: SSH-сессия к зарегистрированному узлу по данным servers.

    Используется модулем MTProxy: генерация конфигурации, bootstrap и снятие
    метрик. Ключ берётся только из edge-реестра, host key сверяется с
    ssh_fingerprint из таблицы servers.
    """
    node = _registry_node(server)
    if not node:
        raise RuntimeError("для этого узла не настроен SSH-контроль")
    return _connect(server, node)
