#!/usr/bin/env python3
"""Fleet Error Watchdog & Telegram Incident Alerts.

Monitors all infrastructure nodes (NL, DE, RU, FL, IT, Worker) for:
- Systemd service failures and crashes
- Critical core services (xray, hysteria, nginx, uebot, vpn-admin, worker, etc.)
- Docker container crashes/exits on edge nodes
- Disk space exhaustion (>= 90%)
- Node reachability timeouts
- Xray client synchronization failures

Immediately reports new incidents with log excerpts to Telegram group `deytt./support/report`.
Throttles ongoing faults to avoid alert fatigue, and sends recovery notifications when resolved.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import html
import json
import logging
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from typing import Any
import urllib.parse
import urllib.request

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("fleet_watchdog")

DEFAULT_STATE_FILE = Path("/opt/deyttvpn/vpn-admin/data/watchdog_state.json")
FALLBACK_STATE_FILE = Path("/tmp/deytt_watchdog_state.json")
ALERT_THROTTLE_SECONDS = 6 * 3600  # 6 hours reminder for persistent unresolved issues
UNREACHABLE_CONFIRMATION_CYCLES = 2  # Require 2 consecutive failed cycles (~2m) before alerting unreachable
DEFAULT_CHAT_ID = os.getenv("WATCHDOG_CHAT_ID", "")

NODES: list[dict[str, Any]] = [
    {
        "id": "nl",
        "name": "Primary node (node-1)",
        "flag": "🇳🇱",
        "mode": "local",
        "core_services": [
            "xray.service",
            "nginx.service",
        ],
    },
    {
        "id": "de",
        "name": "Edge node DE (node-2)",
        "flag": "🇩🇪",
        "mode": "ssh",
        "host": "de.deytt.space",
        "port": 22,
        "user": "root",
        "key": "/home/deploy/.ssh/edge_sync_key",
        "core_services": [
            "xray.service",
            "nginx.service",
            "openflux-manager.service",
            "uebot.service",
            "vpn-admin.service",
        ],
    },
    {
        "id": "ru",
        "name": "Ingress node RU (node-3)",
        "flag": "🇷🇺",
        "mode": "ssh",
        "host": "ru.deytt.space",
        "port": 22,
        "user": "root",
        "key": "/home/deploy/.ssh/ingress_sync_key",
        "address_family": "inet6",
        "core_services": [
            "xray.service",
            "nginx.service",
            "telegram-bridge.service",
        ],
    },
    {
        "id": "fl",
        "name": "Edge node FI (node-4)",
        "flag": "🇫🇮",
        "mode": "ssh",
        "host": os.getenv("WATCHDOG_FI_HOST", "198.51.100.20"),
        "port": 22,
        "user": "root",
        "key": "/home/deploy/.ssh/edge_sync_key",
        "docker_containers": [
            "deytt-edge-xray-1",
            "deytt-edge-nginx-1",
            "deytt-edge-hysteria-apple-1",
            "deytt-edge-hysteria-yandex-1",
            "deytt-edge-hysteria-google-1",
        ],
    },
    {
        "id": "it",
        "name": "Italy (it.deytt.space)",
        "flag": "🇮🇹",
        "mode": "ssh",
        "host": "it.deytt.space",
        "port": 22,
        "user": "deploy",
        "key": "/home/deploy/.ssh/edge_sync_key",
        "known_hosts": "/home/deploy/.ssh/known_hosts",
        "docker_containers": [
            "deytt-edge-xray-1",
            "deytt-edge-nginx-1",
            "deytt-edge-hysteria-apple-1",
            "deytt-edge-hysteria-yandex-1",
            "deytt-edge-hysteria-google-1",
        ],
    },
    {
        "id": "worker",
        "name": "Worker node",
        "flag": "🎵",
        "mode": "ssh",
        "host": os.getenv("WATCHDOG_WORKER_HOST", "203.0.113.30"),
        "port": 22,
        "user": "deploy",
        "key": "/home/deploy/.ssh/id_ed25519",
        "proxy_command": "ssh -o AddressFamily=inet6 -i /home/deploy/.ssh/ingress_sync_key -p 22 -W %h:%p root@ru.deytt.space",
        "jump_node_id": "ru",
        "core_services": [
            "worker.service",
        ],
    },
]

REMOTE_PROBE_SCRIPT = """import subprocess, json, shutil

def run():
    res_failed = subprocess.run(["systemctl", "--plain", "--failed", "--no-legend"], capture_output=True, text=True)
    failed = []
    for line in res_failed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        for p in parts:
            if "." in p and not p.startswith("/"):
                failed.append(p)
                break

    # Core services check
    core_status = {}
    import sys
    args = sys.argv[1:]
    target_services = [a for a in args if a.endswith(".service")]
    for s in target_services:
        p = subprocess.run(["systemctl", "is-active", s], capture_output=True, text=True)
        st = p.stdout.strip()
        if st != "active":
            core_status[s] = st

    # Docker containers check
    docker_status = {}
    target_containers = [a for a in args if not a.endswith(".service")]
    if target_containers and shutil.which("docker"):
        p = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}\\t{{.Status}}"], capture_output=True, text=True)
        for line in p.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split("\\t", 1)
            c_name = parts[0]
            c_stat = parts[1] if len(parts) > 1 else ""
            if c_name in target_containers and not c_stat.startswith("Up"):
                docker_status[c_name] = c_stat

    # Disk usage
    p_df = subprocess.run(["df", "-Pk", "/"], capture_output=True, text=True)
    disk_pct = 0
    df_lines = p_df.stdout.splitlines()
    if len(df_lines) >= 2:
        parts = df_lines[1].split()
        if len(parts) >= 5:
            pct_str = parts[4].rstrip("%")
            if pct_str.isdigit():
                disk_pct = int(pct_str)

    # Fetch logs for issues
    logs = {}
    all_failed_units = set(failed) | set(core_status.keys())
    for u in all_failed_units:
        p_log = subprocess.run(["journalctl", "-u", u, "-n", "12", "--no-pager"], capture_output=True, text=True)
        logs[u] = p_log.stdout.strip()

    for c in docker_status:
        p_log = subprocess.run(["docker", "logs", "--tail", "12", c], capture_output=True, text=True)
        logs[c] = (p_log.stdout + "\\n" + p_log.stderr).strip()

    return {
        "failed_units": failed,
        "inactive_services": core_status,
        "failed_containers": docker_status,
        "disk_pct": disk_pct,
        "logs": logs,
    }

print(json.dumps(run()))
"""


def load_env_credentials() -> tuple[str, str]:
    """Retrieve bot token and support group ID from environment or .env file."""
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    group_id = os.getenv("SUPPORT_GROUP_ID", "").strip()

    if not bot_token or not group_id:
        env_paths = [
            Path("/opt/deyttvpn/vpn-admin/.env"),
            Path("/opt/deyttvpn/uebot/.env"),
            Path(__file__).resolve().parent.parent.parent / ".env",
        ]
        for p in env_paths:
            if p.is_file():
                try:
                    for line in p.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if line.startswith("BOT_TOKEN=") and not bot_token:
                            bot_token = line.split("=", 1)[1].strip().strip('"\'')
                        elif line.startswith("SUPPORT_GROUP_ID=") and not group_id:
                            group_id = line.split("=", 1)[1].strip().strip('"\'')
                except Exception:
                    pass

    return bot_token, group_id or DEFAULT_CHAT_ID


def get_state_file() -> Path:
    if DEFAULT_STATE_FILE.parent.exists():
        return DEFAULT_STATE_FILE
    FALLBACK_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    return FALLBACK_STATE_FILE


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read state file %s: %s", path, exc)
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    tmp_path = path.with_suffix(".tmp")
    try:
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(path)
    except Exception as exc:
        logger.error("Failed to write state file %s: %s", path, exc)


def send_telegram_message(token: str, chat_id: str, text: str) -> bool:
    """Send an HTML formatted message to the Telegram group."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, headers={"User-Agent": "DeyttFleetWatchdog/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            return bool(data.get("ok"))
    except Exception as exc:
        logger.error("Failed to deliver Telegram alert: %s", exc)
        return False


def _truncate_logs(text: str, max_chars: int = 1400) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        return "лог пуст"
    if len(cleaned) > max_chars:
        return "...\n" + cleaned[-max_chars:]
    return cleaned


async def inspect_node(node: dict[str, Any]) -> dict[str, Any]:
    """Execute the remote probe asynchronously, retrying failed SSH probes once."""
    node_id = node["id"]
    targets = list(node.get("core_services", [])) + list(node.get("docker_containers", []))

    if node["mode"] == "local":
        cmd = [sys.executable, "-", *targets]
    else:
        ssh_cmd = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=6",
            "-o", "ConnectionAttempts=3",
            "-o", "ServerAliveInterval=3",
            "-o", "ServerAliveCountMax=2",
            "-o", "StrictHostKeyChecking=accept-new",
            "-p", str(node["port"]),
        ]
        if node.get("known_hosts"):
            ssh_cmd.extend(["-o", f"UserKnownHostsFile={node['known_hosts']}"])
        if node.get("key"):
            ssh_cmd.extend(["-i", str(node["key"])])
        if node.get("address_family"):
            ssh_cmd.extend(["-o", f"AddressFamily={node['address_family']}"])
        if node.get("proxy_command"):
            ssh_cmd.extend(["-o", f"ProxyCommand={node['proxy_command']}"])
        elif node.get("proxy_jump"):
            ssh_cmd.extend(["-J", str(node["proxy_jump"])])
        target_host = f"{node['user']}@{node['host']}"
        cmd = [*ssh_cmd, target_host, "python3", "-", *targets]

    error = "probe failed"
    max_attempts = 2 if node["mode"] == "ssh" else 1
    for attempt in range(max_attempts):
        if attempt > 0:
            await asyncio.sleep(1.0)
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=REMOTE_PROBE_SCRIPT.encode("utf-8")),
                timeout=8.0,
            )
            if proc.returncode == 0:
                raw = stdout.decode("utf-8", errors="replace").strip()
                return {"node": node, "unreachable": False, "data": json.loads(raw)}
            error = stderr.decode("utf-8", errors="replace").strip() or f"exit code {proc.returncode}"
        except asyncio.TimeoutError:
            error = "timeout (8s expired)"
        except Exception as exc:
            error = str(exc)
        finally:
            if proc is not None and proc.returncode is None:
                proc.kill()
                await proc.wait()

    return {"node": node, "unreachable": True, "error": error}


def check_central_xray_sync() -> dict[str, Any] | None:
    """Verify the latest status of xray-client-sync.service on NL."""
    try:
        res = subprocess.run(
            ["systemctl", "show", "xray-client-sync.service", "--property=ExecMainStatus,SubState"],
            capture_output=True, text=True, timeout=3,
        )
        lines = dict(l.split("=", 1) for l in res.stdout.splitlines() if "=" in l)
        status = int(lines.get("ExecMainStatus", "0"))
        substate = lines.get("SubState", "")
        if status != 0 or substate == "failed":
            log_res = subprocess.run(
                ["journalctl", "-u", "xray-client-sync.service", "-n", "15", "--no-pager"],
                capture_output=True, text=True, timeout=4,
            )
            return {
                "key": "nl:failed:xray-client-sync.service",
                "node_flag": "🇳🇱",
                "node_name": "Primary node (node-1)",
                "summary": f"Сбой службы синхронизации Xray клиентов (exit code {status})",
                "logs": log_res.stdout.strip(),
            }
    except Exception:
        pass
    return None


async def run_watchdog_cycle(
    bot_token: str,
    chat_id: str,
    state_file: Path,
    dry_run: bool = False,
    unreachable_confirmation_cycles: int = UNREACHABLE_CONFIRMATION_CYCLES,
) -> dict[str, Any]:
    """Execute a complete health audit cycle across all nodes and dispatch alerts."""
    now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    current_state = load_state(state_file)
    active_issues: dict[str, dict[str, Any]] = {}

    # 1. Inspect all nodes concurrently
    results = await asyncio.gather(*(inspect_node(node) for node in NODES))

    unreachable_node_ids = {item["node"]["id"] for item in results if item.get("unreachable")}

    for item in results:
        node = item["node"]
        node_id = node["id"]
        flag = node["flag"]
        name = node["name"]

        # Suppress alerts for dependent nodes whose jump host is currently unreachable
        jump_id = node.get("jump_node_id")
        if jump_id and jump_id in unreachable_node_ids:
            logger.info(
                "Node %s unreachable due to jump host %s failure; suppressing cascade alert",
                node_id,
                jump_id,
            )
            continue

        if item.get("unreachable"):
            issue_key = f"{node_id}:unreachable"
            active_issues[issue_key] = {
                "node_flag": flag,
                "node_name": name,
                "summary": f"Узел недоступен по сети / SSH: {item.get('error', 'connection failed')}",
                "logs": item.get("error", ""),
            }
            continue

        data = item.get("data", {})
        logs = data.get("logs", {})

        # Check systemctl --failed
        for failed_unit in data.get("failed_units", []):
            issue_key = f"{node_id}:failed:{failed_unit}"
            active_issues[issue_key] = {
                "node_flag": flag,
                "node_name": name,
                "summary": f"Упала системная служба <code>{html.escape(failed_unit)}</code> (systemctl --failed)",
                "logs": logs.get(failed_unit, "нет логов"),
            }

        # Check core services (skip if already captured under failed_units)
        for srv, st in data.get("inactive_services", {}).items():
            if srv in data.get("failed_units", []):
                continue
            issue_key = f"{node_id}:inactive:{srv}"
            active_issues[issue_key] = {
                "node_flag": flag,
                "node_name": name,
                "summary": f"Обязательная служба <code>{html.escape(srv)}</code> не активна (статус: {st})",
                "logs": logs.get(srv, "нет логов"),
            }

        # Check docker containers
        for cnt, st in data.get("failed_containers", {}).items():
            issue_key = f"{node_id}:docker:{cnt}"
            active_issues[issue_key] = {
                "node_flag": flag,
                "node_name": name,
                "summary": f"Docker-контейнер <code>{html.escape(cnt)}</code> не работает (статус: {st})",
                "logs": logs.get(cnt, "нет логов"),
            }

        # Check disk space
        disk_pct = data.get("disk_pct", 0)
        if disk_pct >= 90:
            issue_key = f"{node_id}:disk"
            active_issues[issue_key] = {
                "node_flag": flag,
                "node_name": name,
                "summary": f"Дисковое пространство почти исчерпано: / занят на {disk_pct}%",
                "logs": f"Использование диска: {disk_pct}%\nПорог тревоги: 90%",
            }

    # 2. Check central Xray sync (supersedes generic failed unit for xray-client-sync)
    xray_sync_issue = check_central_xray_sync()
    if xray_sync_issue:
        active_issues[xray_sync_issue["key"]] = xray_sync_issue

    # 3. Process new or persistent issues
    new_alerts_sent = 0
    recoveries_sent = 0

    for issue_key, info in active_issues.items():
        prev_entry = current_state.get(issue_key)
        should_send = False
        is_unreachable = issue_key.endswith(":unreachable")

        if is_unreachable:
            prev_fails = prev_entry.get("fail_count", 0) if prev_entry else 0
            fail_count = prev_fails + 1
            alert_sent = prev_entry.get("alert_sent", False) if prev_entry else False

            if not prev_entry:
                if unreachable_confirmation_cycles <= 1:
                    should_send = True
                    alert_sent = True
                    logger.warning("[ALERT NEW] %s on %s: %s", issue_key, info["node_name"], info["summary"])
                else:
                    should_send = False
                    logger.info("[PENDING UNREACHABLE] %s on %s cycle 1/%d", issue_key, info["node_name"], unreachable_confirmation_cycles)
            elif fail_count >= unreachable_confirmation_cycles and not alert_sent:
                should_send = True
                alert_sent = True
                logger.warning("[ALERT CONFIRMED] %s on %s: %s", issue_key, info["node_name"], info["summary"])
            elif alert_sent and now_ts - prev_entry.get("last_alert", 0) >= ALERT_THROTTLE_SECONDS:
                should_send = True
                logger.warning("[ALERT RECURRING] %s on %s (reminder)", issue_key, info["node_name"])
        else:
            fail_count = 1
            alert_sent = True
            if not prev_entry:
                should_send = True
                logger.warning("[ALERT NEW] %s on %s: %s", issue_key, info["node_name"], info["summary"])
            elif now_ts - prev_entry.get("last_alert", 0) >= ALERT_THROTTLE_SECONDS:
                should_send = True
                logger.warning("[ALERT RECURRING] %s on %s (reminder)", issue_key, info["node_name"])

        if should_send:
            log_snippet = _truncate_logs(info.get("logs", ""))
            msg = (
                f"🔴 <b>[СБОЙ] {info['node_flag']} {info['node_name']}</b>\n\n"
                f"⚠️ <b>Проблема:</b> {info['summary']}\n\n"
                f"📋 <b>Последние логи / вывод:</b>\n"
                f"<pre>{html.escape(log_snippet)}</pre>\n\n"
                f"⏱ <i>{now_str}</i>"
            )
            if not dry_run:
                ok = send_telegram_message(bot_token, chat_id, msg)
                if ok:
                    new_alerts_sent += 1
            else:
                logger.info("[DRY-RUN] Alert message:\n%s", msg)
                new_alerts_sent += 1

            last_alert_ts = now_ts
        else:
            last_alert_ts = prev_entry.get("last_alert", 0) if prev_entry else 0

        current_state[issue_key] = {
            "node_name": info["node_name"],
            "node_flag": info["node_flag"],
            "summary": info["summary"],
            "first_seen": prev_entry.get("first_seen", now_ts) if prev_entry else now_ts,
            "last_alert": last_alert_ts,
            "fail_count": fail_count,
            "alert_sent": alert_sent,
        }

    # 4. Process recoveries (issues that cleared)
    # CRITICAL: A node's internal issues (services, containers, disk) can ONLY be declared
    # recovered if the node was actually reachable and probed in this cycle!
    resolved_keys = [
        k for k in current_state
        if k not in active_issues
        and not any(k.startswith(f"{nid}:") and k != f"{nid}:unreachable" for nid in unreachable_node_ids)
    ]

    for r_key in resolved_keys:
        old_info = current_state.pop(r_key)
        # Suppress recovery alert if unreachable was never dispatched to Telegram
        if r_key.endswith(":unreachable") and not old_info.get("alert_sent", False):
            logger.info("[RECOVERY SILENT] %s on %s recovered before alert threshold", r_key, old_info.get("node_name"))
            continue

        recoveries_sent += 1
        logger.info("[RECOVERY] %s on %s cleared", r_key, old_info.get("node_name"))

        rec_msg = (
            f"🟢 <b>[ВОССТАНОВЛЕНО] {old_info.get('node_flag', '✅')} {old_info.get('node_name', '')}</b>\n\n"
            f"✅ <b>Работа узла нормализована:</b>\n"
            f"Проблема устранена: {old_info.get('summary', r_key)}\n\n"
            f"⏱ <i>{now_str}</i>"
        )
        if not dry_run:
            send_telegram_message(bot_token, chat_id, rec_msg)
        else:
            logger.info("[DRY-RUN] Recovery message:\n%s", rec_msg)

    # 5. Persist state
    if not dry_run:
        save_state(state_file, current_state)

    return {
        "active_issues": len(active_issues),
        "alerts_dispatched": new_alerts_sent,
        "recoveries_dispatched": recoveries_sent,
    }


def main():
    parser = argparse.ArgumentParser(description="Fleet Error Watchdog & Telegram Notifier")
    parser.add_argument("--dry-run", action="store_true", help="Audit without dispatching Telegram alerts")
    parser.add_argument("--test-alert", action="store_true", help="Send a test notification to Telegram to verify integration")
    parser.add_argument("--state-file", type=Path, default=get_state_file(), help="Path to state JSON")
    args = parser.parse_args()

    bot_token, chat_id = load_env_credentials()
    if not bot_token:
        logger.error("BOT_TOKEN is not configured")
        sys.exit(1)

    if args.test_alert:
        now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        test_msg = (
            "🔔 <b>[ТЕСТ ОПОВЕЩЕНИЙ ФЛОТА]</b>\n\n"
            "Интеграция сторожевого таймера <b>Deytt Fleet Watchdog</b> с группой отчётов активна.\n"
            "Мониторинг охватывает ноды: 🇳🇱 NL, 🇩🇪 DE, 🇷🇺 RU, 🇫🇮 FI, 🇮🇹 IT, Worker.\n\n"
            f"⏱ <i>{now_str}</i>"
        )
        ok = send_telegram_message(bot_token, chat_id, test_msg)
        if ok:
            print("Test alert sent successfully.")
            sys.exit(0)
        else:
            print("Failed to send test alert.")
            sys.exit(2)

    result = asyncio.run(run_watchdog_cycle(
        bot_token=bot_token,
        chat_id=chat_id,
        state_file=args.state_file,
        dry_run=args.dry_run,
    ))
    logger.info(
        "Watchdog cycle completed: active=%d alerts=%d recoveries=%d",
        result["active_issues"],
        result["alerts_dispatched"],
        result["recoveries_dispatched"],
    )


if __name__ == "__main__":
    main()
