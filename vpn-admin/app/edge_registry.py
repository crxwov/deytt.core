"""Атомарный runtime-реестр edge-узлов для Happ и Xray."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable

from app.config import settings


def registry_path() -> Path:
    return Path(settings.edge_registry_path)


def load_registry(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or registry_path()
    if not target.exists():
        return []
    value = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError("реестр edge-узлов должен быть JSON-массивом объектов")
    return value


def write_registry(nodes: Iterable[dict[str, Any]], path: Path | None = None) -> None:
    target = path or registry_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    payload = json.dumps(list(nodes), ensure_ascii=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", delete=False, dir=target.parent,
    ) as handle:
        handle.write(payload)
        temporary = Path(handle.name)
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)


def upsert_registry_node(node: dict[str, Any], path: Path | None = None) -> list[dict[str, Any]]:
    target = path or registry_path()
    nodes = load_registry(target)
    domain = str(node["domain"]).lower()
    nodes = [item for item in nodes if str(item.get("domain", "")).lower() != domain]
    nodes.append(node)
    write_registry(nodes, target)
    return nodes


def remove_registry_node(domain: str, path: Path | None = None) -> list[dict[str, Any]]:
    target = path or registry_path()
    normalized = domain.lower()
    nodes = [
        item for item in load_registry(target)
        if str(item.get("domain", "")).lower() != normalized
    ]
    write_registry(nodes, target)
    return nodes


def happ_nodes() -> list[dict[str, Any]]:
    return [
        {
            "label": item["label"],
            "hysteria_host": item["domain"],
            "hysteria_front_host": item.get("hysteria_front_host", ""),
            "hysteria_sni_host": item.get("hysteria_sni_host", ""),
            "vless_host": item["domain"],
            "vless_front_host": item.get("vless_front_host", ""),
            "vless_transport": item.get("vless_transport", settings.vless_transport),
            "vless_ws_path": item.get("vless_ws_path", ""),
            "tcp_relay_host": item.get("tcp_relay_host", ""),
            "tcp_relay_port": item.get("tcp_relay_port", 443),
            "trojan_host": item.get("trojan_host", ""),
            "trojan_ws_path": item.get("trojan_ws_path", ""),
            "include_cert_pin": False,
            "include_obfs": settings.hysteria_edge_obfs_enabled and bool(item.get("include_obfs", True)),
            "hysteria_port_overrides": item.get("hysteria_port_overrides", {}),
        }
        for item in load_registry()
        if item.get("active", True) and item.get("domain") and item.get("label")
    ]


def xray_replicas() -> list[dict[str, Any]]:
    replicas = []
    for item in load_registry():
        if not item.get("active", True) or not item.get("ssh_host") or not item.get("ssh_key"):
            continue
        replica = {
            "host": item["ssh_host"],
            "user": item.get("ssh_user", "root"),
            "port": int(item.get("ssh_port", 22)),
            "ssh_key": item["ssh_key"],
        }
        if item.get("known_hosts"):
            replica["known_hosts"] = item["known_hosts"]
        if item.get("xray_mode") == "docker":
            replica["mode"] = "docker"
        replicas.append(replica)
    return replicas
