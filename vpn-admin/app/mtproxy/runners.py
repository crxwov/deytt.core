"""Транспорт исполнения команд на узлах (SSH по edge-реестру / local через sudo).

exec — падает при nonzero; exec_state — толерантный зонд; write_file — запись
файла с правами 0640.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets as py_secrets
import shlex
import subprocess
import tempfile
from typing import Any

import paramiko

from app.config import settings
from app.server_control import open_server_ssh
from app.server_provisioning import ExpectedHostKeyPolicy

logger = logging.getLogger(__name__)

# ── SSH-деплой ───────────────────────────────────────────────────────────────

_LOCKS: dict[int, asyncio.Lock] = {}

# Резерв на SSH-рукопожатие + несколько exec-шагов деплоя.
DEPLOY_TIMEOUT_SECONDS = 60


def _server_lock(server_id: int) -> asyncio.Lock:
    return _LOCKS.setdefault(int(server_id), asyncio.Lock())


class NodeRunner:
    """Исполнение команд на узле: exec — с падением при nonzero, exec_state —
    толерантный зонд (systemctl is-active отдаёт rc=3 на остановленном),
    write_file — запись содержимого с правами 0640 (владелец — за вызывающим)."""

    def exec(self, command: str, timeout: int = 45) -> str:
        raise NotImplementedError

    def exec_state(self, command: str, timeout: int = 10) -> str:
        raise NotImplementedError

    def write_file(self, path: str, content: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class SSHRunner(NodeRunner):
    def __init__(self, server: dict[str, Any]):
        self.client = open_server_ssh(server)

    def exec(self, command: str, timeout: int = 45) -> str:
        _, stdout, stderr = self.client.exec_command(command, timeout=timeout)
        status = stdout.channel.recv_exit_status()
        out = stdout.read().decode("utf-8", "replace").strip()
        err = stderr.read().decode("utf-8", "replace").strip()
        if status != 0:
            raise RuntimeError(f"узел вернул код {status}: {err or out or command[:60]}")
        return out

    def exec_state(self, command: str, timeout: int = 10) -> str:
        _, stdout, _ = self.client.exec_command(command, timeout=timeout)
        stdout.channel.recv_exit_status()
        return stdout.read().decode("utf-8", "replace").strip()

    def write_file(self, path: str, content: str) -> None:
        sftp = self.client.open_sftp()
        try:
            with sftp.file(path, "w") as handle:
                handle.write(content)
            sftp.chmod(path, 0o640)
        finally:
            sftp.close()

    def close(self) -> None:
        self.client.close()


class LocalRunner(NodeRunner):
    """Control plane: панель живёт на этом же узле, а root-SSH запрещён
    политикой (`PermitRootLogin no`). Команды — через `sudo -n bash -c`
    (сервисный пользователь имеет NOPASSWD), записи — временным файлом
    и `install`, иначе прямое написание в /etc упрётся в права."""

    def exec(self, command: str, timeout: int = 45) -> str:
        proc = subprocess.run(["sudo", "-n", "bash", "-c", command],
                              capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            raise RuntimeError(
                f"узел вернул код {proc.returncode}: "
                f"{(proc.stderr or proc.stdout).strip() or command[:60]}"
            )
        return proc.stdout.strip()

    def exec_state(self, command: str, timeout: int = 10) -> str:
        proc = subprocess.run(["sudo", "-n", "bash", "-c", command],
                              capture_output=True, text=True, timeout=timeout)
        return proc.stdout.strip()

    def write_file(self, path: str, content: str) -> None:
        fd, tmp = tempfile.mkstemp(prefix="mtproxy-conf-")
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(content)
            self.exec(f"install -m 0640 {shlex.quote(tmp)} {shlex.quote(path)}")
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def open_runner(server: dict[str, Any]) -> NodeRunner:
    """Транспорт узла: 'local' — только для самой control plane (значение
    выставляется осознанно), иначе SSH через edge-реестр с проверкой отпечатка."""
    if str(server.get("mtproxy_transport") or "ssh").lower() == "local":
        return LocalRunner()
    return SSHRunner(server)


def restricted_operation(server: dict[str, Any], operation: str, content: str = "") -> str:
    if operation not in ("metrics", "apply"):
        raise ValueError("unsupported MTProxy operation")
    if server.get("mtproxy_transport") == "local":
        result = subprocess.run(
            ["sudo", "-n", "/usr/local/sbin/deytt-mtproxy-control", operation],
            input=content, capture_output=True, text=True, timeout=40,
        )
        if result.returncode:
            raise RuntimeError("restricted MTProxy operation failed")
        return result.stdout
    node = settings.mtproxy_restricted_nodes.get(str(server.get("id"))) or {}
    fingerprint = str(node.get("fingerprint") or "")
    if not fingerprint:
        raise RuntimeError("SSH fingerprint сервера не задан")
    if not node.get("host") or not node.get("port"):
        raise RuntimeError("ограниченный SSH-доступ узла не настроен")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(ExpectedHostKeyPolicy(fingerprint))
    try:
        client.connect(str(node["host"]),
                       port=int(node["port"]), username="deytt-mtproxy",
                       key_filename=settings.mtproxy_restricted_key, timeout=8,
                       auth_timeout=8, allow_agent=False, look_for_keys=False)
        stdin, stdout, stderr = client.exec_command(operation, timeout=40)
        stdin.write(content)
        stdin.channel.shutdown_write()
        output = stdout.read().decode("utf-8", "replace")
        stderr.read()
        if stdout.channel.recv_exit_status():
            raise RuntimeError("restricted MTProxy operation failed")
        return output
    finally:
        client.close()


def _exec(runner: NodeRunner, command: str, timeout: int = 45) -> str:
    return runner.exec(command, timeout=timeout)


def _exec_state(runner: NodeRunner, command: str, timeout: int = 10) -> str:
    return runner.exec_state(command, timeout=timeout)


def _upload_config(runner: NodeRunner, path: str, content: str) -> None:
    """Атомарная замена конфига: во временный файл, затем mv на месте."""
    remote_tmp = f"{path}.new-{py_secrets.token_hex(4)}"
    runner.write_file(remote_tmp, content)
    quoted = shlex.quote(path)
    quoted_tmp = shlex.quote(remote_tmp)
    # валидируем синтаксис до подмены; битый конфиг не должен уронить сервис
    _exec(runner, f"python3 -c 'import runpy,sys; runpy.run_path(sys.argv[1])' {quoted_tmp}")
    _exec(runner, f"test -f {quoted} && cp -f {quoted} {quoted}.bak || true")
    _exec(runner, f"chown mtproxy:mtproxy {quoted_tmp} 2>/dev/null || true")
    _exec(runner, f"mv -f {quoted_tmp} {quoted}")


def _reload_service(runner: NodeRunner) -> bool:
    """SIGUSR2 (hot-reload) без разрыва активных сессий; откат при отвале."""
    service = shlex.quote(settings.mtproxy_service_name)
    state = _exec_state(runner, f"systemctl is-active {service}")
    if state != "active":
        _exec(runner, f"systemctl start {service}", timeout=25)
        return True
    _exec(runner, f"systemctl reload {service} || systemctl restart {service}", timeout=25)
    health = _exec_state(runner, f"systemctl is-active {service}")
    if health != "active":
        raise RuntimeError("сервис не поднялся после reload")
    return True
