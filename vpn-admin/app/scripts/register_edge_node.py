#!/usr/bin/env python3
"""Безопасно добавить edge-узел в Happ и синхронизировать Xray."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from dotenv import dotenv_values


HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


def parse_json_list(raw_value: str | None, variable_name: str) -> list[dict[str, Any]]:
    """Прочитать список объектов из переменной окружения."""
    if not raw_value:
        return []
    try:
        value = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{variable_name} содержит некорректный JSON") from exc
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError(f"{variable_name} должен быть JSON-массивом объектов")
    return value


def validate_host(value: str, field_name: str) -> str:
    """Проверить доменное имя или адрес, передаваемый SSH и в подписку."""
    normalized = value.strip().lower()
    if not HOST_RE.fullmatch(normalized):
        raise ValueError(f"{field_name} содержит недопустимое имя хоста")
    return normalized


def update_edge_lists(
    env_values: dict[str, str | None], *, label: str, domain: str,
    ssh_host: str, ssh_user: str, ssh_port: int, ssh_key: str,
    trojan_host: str, xray_mode: str = "native", known_hosts: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Вернуть полные списки edge-узлов и Xray-реплик."""
    nodes = parse_json_list(env_values.get("EDGE_NODES_JSON"), "EDGE_NODES_JSON")
    replicas = parse_json_list(env_values.get("XRAY_REPLICAS_JSON"), "XRAY_REPLICAS_JSON")

    legacy_xray_host = env_values.get("XRAY_REPLICA_HOST") or ""
    if legacy_xray_host and not any(replica.get("host") == legacy_xray_host for replica in replicas):
        replicas.insert(0, {
            "host": legacy_xray_host,
            "user": env_values.get("XRAY_REPLICA_USER") or "root",
            "port": int(env_values.get("XRAY_REPLICA_PORT") or 22),
            "ssh_key": env_values.get("XRAY_REPLICA_SSH_KEY") or "",
        })

    previous_node = next((item for item in nodes if item.get("hysteria_host") == domain), {})
    node = {
        **previous_node,
        "label": label,
        "hysteria_host": domain,
        "vless_host": previous_node.get("vless_host") or domain,
        "trojan_host": trojan_host,
    }
    node.setdefault("include_cert_pin", False)
    node.setdefault("include_obfs", True)
    same_label = next((item for item in nodes if item.get("label") == label), None)
    if same_label and same_label.get("hysteria_host") != domain:
        raise ValueError(f"метка {label!r} уже назначена другому региону")
    nodes = [item for item in nodes if item.get("hysteria_host") != domain]
    nodes.append(node)

    if xray_mode not in {"native", "docker"}:
        raise ValueError("xray_mode должен быть native или docker")
    previous_replica = next((item for item in replicas if item.get("host") == ssh_host), {})
    replica = {
        "host": ssh_host, "user": ssh_user, "port": ssh_port,
        "ssh_key": ssh_key,
    }
    known_hosts = known_hosts or previous_replica.get("known_hosts")
    if known_hosts:
        replica["known_hosts"] = known_hosts
    if xray_mode == "docker":
        replica["mode"] = "docker"
    replicas = [item for item in replicas if item.get("host") != ssh_host]
    replicas.append(replica)
    return nodes, replicas


def write_text_atomically(env_path: Path, content: str) -> None:
    """Атомарно записать `.env`, сохранив права доступа файла."""
    metadata = env_path.stat()
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=env_path.parent) as handle:
        handle.write(content)
        temp_path = Path(handle.name)
    if os.geteuid() == 0:
        os.chown(temp_path, metadata.st_uid, metadata.st_gid)
    os.chmod(temp_path, metadata.st_mode & 0o777)
    os.replace(temp_path, env_path)


def write_env_values(env_path: Path, original_text: str, updates: dict[str, str]) -> None:
    """Атомарно заменить только указанные переменные, сохраняя остальной .env."""
    lines = original_text.splitlines(keepends=True)
    remaining = set(updates)
    rendered: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
        if key in updates:
            rendered.append(f"{key}={updates[key]}\n")
            remaining.remove(key)
        else:
            rendered.append(line)
    for key in sorted(remaining):
        rendered.append(f"{key}={updates[key]}\n")

    write_text_atomically(env_path, "".join(rendered))


def run_checked(command: list[str], cwd: Path) -> None:
    """Запустить операцию, не печатая секреты из .env."""
    result = subprocess.run(command, cwd=cwd, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"не выполнена команда: {' '.join(command[:3])}")


def verify_ssh_access(
    host: str, user: str, port: int, ssh_key: str, cwd: Path,
    known_hosts: str | None = None,
) -> None:
    """Проверить ключ, доступ и известный host key до смены центральной конфигурации."""
    try:
        command = [
            "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=10",
        ]
        if known_hosts:
            command.extend(["-o", f"UserKnownHostsFile={known_hosts}"])
        command.extend(["-i", ssh_key, "-p", str(port), f"{user}@{host}", "true"])
        result = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("SSH-проверка edge-узла не пройдена") from exc
    if result.returncode != 0:
        raise RuntimeError("SSH-проверка edge-узла не пройдена")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, help="Например: 🇩🇪")
    parser.add_argument("--domain", required=True, help="Публичный домен нового edge-узла")
    parser.add_argument("--trojan-host", required=True, help="TLS-домен Trojan+WebSocket")
    parser.add_argument("--ssh-host", help="SSH-имя узла; по умолчанию --domain")
    parser.add_argument("--ssh-user", default="root")
    parser.add_argument("--ssh-port", type=int, default=22)
    parser.add_argument("--ssh-key", required=True, help="Абсолютный путь к ключу синхронизации")
    parser.add_argument("--known-hosts", type=Path, help="Файл known_hosts для этого edge-узла")
    parser.add_argument("--xray-mode", choices=("native", "docker"), default="native")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--service", default="vpn-admin", help="Имя systemd-сервиса")
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--no-sync", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        domain = validate_host(args.domain, "--domain")
        trojan_host = validate_host(args.trojan_host, "--trojan-host")
        ssh_host = validate_host(args.ssh_host or domain, "--ssh-host")
        if not args.label.strip():
            raise ValueError("--label не может быть пустым")
        if not args.ssh_user or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", args.ssh_user):
            raise ValueError("--ssh-user содержит недопустимое имя")
        if not 1 <= args.ssh_port <= 65535:
            raise ValueError("--ssh-port должен быть в диапазоне 1..65535")
        if not args.ssh_key.startswith("/"):
            raise ValueError("--ssh-key должен быть абсолютным путём")
        if not Path(args.ssh_key).is_file():
            raise ValueError("--ssh-key не найден")
        known_hosts = None
        if args.known_hosts:
            if not args.known_hosts.is_absolute() or not args.known_hosts.is_file():
                raise ValueError("--known-hosts должен быть существующим абсолютным файлом")
            known_hosts = str(args.known_hosts)
        env_path = args.env_file.resolve()
        original_text = env_path.read_text(encoding="utf-8")
        verify_ssh_access(
            ssh_host, args.ssh_user, args.ssh_port, args.ssh_key, env_path.parent,
            known_hosts=known_hosts,
        )
        values = dotenv_values(env_path)
        nodes, replicas = update_edge_lists(
            values, label=args.label.strip(), domain=domain, ssh_host=ssh_host,
            ssh_user=args.ssh_user, ssh_port=args.ssh_port, ssh_key=args.ssh_key,
            trojan_host=trojan_host, xray_mode=args.xray_mode,
            known_hosts=known_hosts,
        )
        updates = {
            "EDGE_NODES_JSON": json.dumps(nodes, ensure_ascii=False, separators=(",", ":")),
            "XRAY_REPLICAS_JSON": json.dumps(replicas, ensure_ascii=False, separators=(",", ":")),
        }
        write_env_values(env_path, original_text, updates)
        print(f"[EDGE REGISTER] сохранён регион {args.label} ({domain})")

        try:
            if not args.no_restart:
                run_checked(["systemctl", "restart", args.service], env_path.parent)
            if not args.no_sync:
                run_checked([sys.executable, "app/scripts/sync_xray_clients.py"], env_path.parent)
        except Exception:
            write_text_atomically(env_path, original_text)
            if not args.no_restart:
                subprocess.run(["systemctl", "restart", args.service], cwd=env_path.parent, check=False)
            raise

        print("[EDGE REGISTER] регион добавлен во все Happ-подписки")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"[EDGE REGISTER] ошибка: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
