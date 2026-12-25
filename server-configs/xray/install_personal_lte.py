#!/usr/bin/env python3
"""Install an isolated LTE route with a timed, fail-safe nginx rollback."""

import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NGINX = Path("/etc/nginx/sites-enabled/de-xhttp.conf").resolve()
STATE = Path("/var/lib/deytt-personal-lte-install")
ENV = Path("/etc/deytt/personal-lte.env")
SNIPPET = Path("/etc/nginx/snippets/deytt-personal-lte.conf")
SCRIPT = Path("/usr/local/lib/deytt/personal_lte.py")
GUARD = Path("/usr/local/libexec/deytt-xray-config-guard.py")
UNIT_DIR = Path("/etc/systemd/system")
UNITS = ("deytt-personal-lte.service", "deytt-personal-lte-refresh.service",
         "deytt-personal-lte-refresh.path", "deytt-personal-lte-refresh.timer")
MARKER = "    location ^~ /api/v2/stream-events {"
INCLUDE = "    include /etc/nginx/snippets/deytt-personal-lte.conf;\n"
ROLLBACK_TIMER = "deytt-personal-lte-rollback"


def run(*args: str) -> None:
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stop_timer() -> None:
    subprocess.run(["systemctl", "stop", ROLLBACK_TIMER + ".timer"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def rollback() -> None:
    state = json.loads((STATE / "state.json").read_text())
    current = sha(NGINX.read_bytes())
    if current not in {state["before"], state["after"]}:
        raise RuntimeError("nginx changed since install; refusing rollback")
    for unit in ("deytt-personal-lte-refresh.path", "deytt-personal-lte-refresh.timer",
                 "deytt-personal-lte.service"):
        subprocess.run(["systemctl", "disable", "--now", unit],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if current == state["after"]:
        NGINX.write_bytes((STATE / "nginx.backup").read_bytes())
        run("nginx", "-t")
        run("systemctl", "reload", "nginx")
    for path in (ENV, SNIPPET, SCRIPT, *(UNIT_DIR / unit for unit in UNITS)):
        path.unlink(missing_ok=True)
    run("systemctl", "daemon-reload")
    stop_timer()
    shutil.rmtree(STATE)
    print("rollback_ok")


def install(owner: str) -> None:
    if not owner.isdecimal() or owner == "0":
        raise ValueError("invalid owner")
    targets = (ENV, SNIPPET, SCRIPT, *(UNIT_DIR / unit for unit in UNITS))
    if STATE.exists() or any(path.exists() for path in targets):
        raise RuntimeError("personal LTE installation already exists")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 20447))
    spec = importlib.util.spec_from_file_location("lte_config", REPO / "server-configs/xray/personal_lte.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    clients = module.active_client(json.loads(module.SOURCE.read_text()), owner)
    if len(clients) != 1:
        raise RuntimeError("active owner not found in the synced Xray configuration")
    original = NGINX.read_bytes()
    if original.decode().count(MARKER) != 3:
        raise RuntimeError("unexpected nginx layout")
    candidate = original.decode().replace(MARKER, INCLUDE + MARKER).encode()
    STATE.mkdir(mode=0o700, parents=True)
    (STATE / "nginx.backup").write_bytes(original)
    (STATE / "state.json").write_text(json.dumps({"before": sha(original), "after": sha(candidate)}))
    try:
        run("systemd-run", "--quiet", "--unit=" + ROLLBACK_TIMER, "--on-active=300s",
            "/usr/bin/python3", str(Path(__file__).resolve()), "rollback")
        run("systemctl", "is-active", "--quiet", ROLLBACK_TIMER + ".timer")
        for path in (ENV.parent, SNIPPET.parent, SCRIPT.parent, GUARD.parent):
            path.mkdir(mode=0o755, parents=True, exist_ok=True)
        ENV.write_text(f"DEYTT_LTE_OWNER_TG_ID={owner}\n")
        ENV.chmod(0o600)
        shutil.copyfile(REPO / "server-configs/nginx/de-personal-lte.conf", SNIPPET)
        shutil.copyfile(REPO / "server-configs/xray/personal_lte.py", SCRIPT)
        if not GUARD.exists():
            run("install", "-o", "root", "-g", "root", "-m", "0755",
                str(REPO / "vpn-admin/app/scripts/xray_config_guard.py"), str(GUARD))
        for unit in UNITS:
            shutil.copyfile(REPO / "server-configs/systemd" / unit, UNIT_DIR / unit)
        if sha(NGINX.read_bytes()) != sha(original):
            raise RuntimeError("nginx changed during installation")
        NGINX.write_bytes(candidate)
        run("nginx", "-t")
        run("systemctl", "daemon-reload")
        for unit in ("deytt-personal-lte.service", "deytt-personal-lte-refresh.path",
                     "deytt-personal-lte-refresh.timer"):
            run("systemctl", "enable", "--now", unit)
        run("systemctl", "is-active", "--quiet", "deytt-personal-lte.service")
        run("systemctl", "reload", "nginx")
        print("installed_pending_verification")
    except BaseException:
        rollback()
        raise


def main() -> None:
    if sys.argv[1:] == ["install"]:
        install(sys.stdin.read().strip())
    elif sys.argv[1:] == ["rollback"]:
        rollback()
    elif sys.argv[1:] == ["confirm"]:
        if not STATE.exists():
            raise RuntimeError("no pending installation")
        state = json.loads((STATE / "state.json").read_text())
        if sha(NGINX.read_bytes()) != state["after"]:
            raise RuntimeError("nginx changed since installation")
        run("nginx", "-t")
        run("systemctl", "is-active", "--quiet", "deytt-personal-lte.service")
        run("systemctl", "is-active", "--quiet", "deytt-personal-lte-refresh.path")
        run("systemctl", "is-active", "--quiet", "deytt-personal-lte-refresh.timer")
        run("systemctl", "stop", ROLLBACK_TIMER + ".timer")
        print("confirmed")
    else:
        raise ValueError("expected install, rollback or confirm")


if __name__ == "__main__":
    main()
