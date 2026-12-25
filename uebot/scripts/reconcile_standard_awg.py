#!/usr/bin/env python3
"""Reconcile active standard AWG clients with the live awg0 interface."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BOT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(BOT_DIR))

from dotenv import load_dotenv  # noqa: E402

if env_file := os.environ.get("UEBOT_ENV_FILE"):
    load_dotenv(env_file, override=False)

from awg_config import (  # noqa: E402
    STANDARD_AWG_INTERFACE,
    STANDARD_AWG_PORT,
    STANDARD_AWG_PARAMS,
    STANDARD_AWG_PARAMS_TEXT,
    normalize_standard_awg_config,
    parse_awg_config,
    standard_awg_validation_errors,
)
from config import AWG_INTERFACES, AWG_PATH, DATABASE_DSN  # noqa: E402

import asyncpg  # noqa: E402


def run_awg(*args: str) -> str:
    result = subprocess.run(
        ["sudo", "-n", AWG_PATH, *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return result.stdout.strip()


def live_state(interface: str) -> tuple[str, dict[str, int], dict[str, str]]:
    server_pubkey = run_awg("show", interface, "public-key")
    output = run_awg("show", interface)
    params: dict[str, int] = {}
    wanted = {key.lower() for key in STANDARD_AWG_PARAMS}
    for line in output.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        if key.lower() in wanted:
            try:
                params[key.lower()] = int(value.strip())
            except ValueError:
                pass
    peers: dict[str, str] = {}
    for line in run_awg("show", interface, "allowed-ips").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            peers[parts[0]] = parts[1]
    return server_pubkey, params, peers


def client_target(row) -> tuple[int, str, Path]:
    ip = str(row["ip_address"] or "")
    if not ip.startswith("10.8.0."):
        raise RuntimeError("active AWG client has an unknown subnet")
    port = STANDARD_AWG_PORT
    info = AWG_INTERFACES[port]
    return port, info["interface"], Path(info["conf"])


def validate_preflight(rows, states):
    pubkeys = [str(row["client_pubkey"] or "") for row in rows]
    ips = [str(row["ip_address"] or "") for row in rows]
    if not rows:
        raise RuntimeError("no active standard AWG clients found")
    if "" in pubkeys or len(set(pubkeys)) != len(pubkeys):
        raise RuntimeError("active standard AWG client public keys are missing or duplicated")
    if "" in ips or len(set(ips)) != len(ips):
        raise RuntimeError("active standard AWG client IPs are missing or duplicated")

    normalized = []
    missing = []
    for row in rows:
        port, interface_name, _ = client_target(row)
        server_pubkey, params, peers = states[interface_name]
        reverse_peers = {allowed: pubkey for pubkey, allowed in peers.items()}
        parsed = parse_awg_config(str(row["config"] or ""))
        config_ip = parsed["interface"].get("Address", "").split("/", 1)[0]
        if config_ip != row["ip_address"]:
            raise RuntimeError("database IP and config address differ")
        expected_params = STANDARD_AWG_PARAMS
        new_config = normalize_standard_awg_config(
            str(row["config"]), server_pubkey,
            endpoint_port=port, expected_params=expected_params,
        )
        normalized.append((row["id"], new_config, port, interface_name, expected_params))
        expected_allowed = f"{row['ip_address']}/32"
        current_allowed = peers.get(row["client_pubkey"])
        conflicting_pubkey = reverse_peers.get(expected_allowed)
        if current_allowed != expected_allowed:
            if conflicting_pubkey and conflicting_pubkey != row["client_pubkey"]:
                raise RuntimeError("an AWG address is already owned by another live peer")
            missing.append((interface_name, row["client_pubkey"], expected_allowed))

    for interface_name in (STANDARD_AWG_INTERFACE,):
        if interface_name not in states:
            continue
        _, params, _ = states[interface_name]
        if any(
            int(params.get(key.lower(), 0)) != expected
            for key, expected in STANDARD_AWG_PARAMS.items()
        ):
            raise RuntimeError(f"live {interface_name} parameters differ from canonical")
    return normalized, missing


def create_backups(rows, conf_paths: set[Path], backup_dir: Path) -> tuple[Path, dict[Path, Path]]:
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(backup_dir, 0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    db_backup = backup_dir / f"standard-awg-clients-{stamp}.json"
    payload = [
        {"id": row["id"], "config": row["config"]}
        for row in rows
    ]
    fd = os.open(db_backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    conf_backups = {}
    for conf_path in conf_paths:
        conf_backup = backup_dir / f"{conf_path.name}-{stamp}.bak"
        shutil.copy2(conf_path, conf_backup)
        os.chmod(conf_backup, 0o600)
        conf_backups[conf_path] = conf_backup
    return db_backup, conf_backups


async def reconcile(
    apply: bool, backup_dir: Path, *, skip_unknown_subnets: bool = False
) -> None:
    conn = await asyncpg.connect(DATABASE_DSN, command_timeout=30)
    added_peers: list[tuple[str, str]] = []
    conf_backups: dict[Path, Path] = {}
    try:
        rows = await conn.fetch(
            """
            SELECT id, config, client_pubkey, ip_address
            FROM clients
            WHERE type='wireguard' AND is_active=1
            ORDER BY id
            """
        )
        known_rows = []
        unknown_subnets = 0
        for row in rows:
            try:
                client_target(row)
            except RuntimeError:
                if not skip_unknown_subnets:
                    raise
                unknown_subnets += 1
            else:
                known_rows.append(row)
        rows = known_rows
        if unknown_subnets:
            print(f"preflight: unknown_subnets_skipped={unknown_subnets}")
        interfaces = {client_target(row)[1] for row in rows}
        states = {interface: live_state(interface) for interface in interfaces}
        normalized, missing = validate_preflight(rows, states)
        changed = sum(1 for row, item in zip(rows, normalized) if row["config"] != item[1])
        print(f"preflight: clients={len(rows)} configs_to_update={changed} peers_to_add={len(missing)}")
        if not apply:
            return

        conf_paths = {client_target(row)[2] for row in rows}
        _, conf_backups = create_backups(rows, conf_paths, backup_dir)
        missing_by_interface: dict[str, list[tuple[str, str]]] = {}
        for interface_name, pubkey, allowed_ip in missing:
            run_awg("set", interface_name, "peer", pubkey, "allowed-ips", allowed_ip)
            added_peers.append((interface_name, pubkey))
            missing_by_interface.setdefault(interface_name, []).append((pubkey, allowed_ip))
        for interface_name, peers_to_add in missing_by_interface.items():
            conf_path = next(
                path for port, info in AWG_INTERFACES.items()
                if info["interface"] == interface_name
                for path in (Path(info["conf"]),)
            )
            with conf_path.open("a", encoding="utf-8") as handle:
                for pubkey, allowed_ip in peers_to_add:
                    handle.write(f"\n[Peer]\nPublicKey = {pubkey}\nAllowedIPs = {allowed_ip}\n")

        states = {interface: live_state(interface) for interface in interfaces}
        for row, (_, config_text, port, interface_name, expected_params) in zip(rows, normalized):
            server_pubkey, params, peers = states[interface_name]
            errors = standard_awg_validation_errors(
                config_text, server_pubkey, params,
                row["client_pubkey"], peers,
                endpoint_port=port, expected_params=expected_params,
            )
            if errors:
                raise RuntimeError("pre-commit validation failed")

        async with conn.transaction():
            for client_id, config_text, _, _, _ in normalized:
                await conn.execute(
                    "UPDATE clients SET config=$1 WHERE id=$2", config_text, client_id
                )
            profiles = await conn.fetch(
                "SELECT id, config_json FROM obfuscation_profiles "
                "WHERE protocol='amneziawg' AND port=$1",
                STANDARD_AWG_PORT,
            )
            for profile in profiles:
                try:
                    config_json = json.loads(profile["config_json"] or "{}")
                except (TypeError, json.JSONDecodeError):
                    config_json = {}
                config_json["awg_params"] = STANDARD_AWG_PARAMS_TEXT
                await conn.execute(
                    "UPDATE obfuscation_profiles SET config_json=$1 WHERE id=$2",
                    json.dumps(config_json, ensure_ascii=False),
                    profile["id"],
                )

        print(f"applied: clients={len(rows)} updated={changed} peers_added={len(missing)}")
    except Exception:
        for interface_name, pubkey in added_peers:
            try:
                run_awg("set", interface_name, "peer", pubkey, "remove")
            except Exception:
                pass
        for conf_path, conf_backup in conf_backups.items():
            shutil.copy2(conf_backup, conf_path)
        raise
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--skip-unknown-subnets", action="store_true")
    parser.add_argument(
        "--backup-dir", type=Path,
        default=Path.home() / "deploy-backups" / "awg-reconcile",
    )
    args = parser.parse_args()
    asyncio.run(reconcile(
        args.apply,
        args.backup_dir,
        skip_unknown_subnets=args.skip_unknown_subnets,
    ))


if __name__ == "__main__":
    main()
