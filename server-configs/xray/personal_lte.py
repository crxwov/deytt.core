#!/usr/bin/env python3
"""Keep one isolated LTE inbound aligned with the active Xray client list."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path("/usr/local/etc/xray/config.json")
RUNTIME = Path("/run/deytt-personal-lte/config.json")
GUARD = Path("/usr/local/libexec/deytt-xray-config-guard.py")
API_SOCKET = "/run/deytt-personal-lte/handler.sock"
PATH = os.getenv("LTE_PATH", "/assets/REPLACE_WITH_LTE_PATH/stream/")
PORT = 20447


def active_client(config: dict, owner: str | None = None) -> list[dict]:
    matches = [i for i in config.get("inbounds", []) if i.get("port") == 20443
               and i.get("protocol") == "vless"]
    if len(matches) != 1:
        raise ValueError("main VLESS inbound not found uniquely")
    all_clients = matches[0].get("settings", {}).get("clients", [])
    if owner is not None and owner != "":
        if not owner.isdecimal():
            raise ValueError("invalid LTE owner")
        email = f"tg-{owner}@deytt.invalid"
        clients = [c for c in all_clients if c.get("email") == email]
    else:
        clients = [c for c in all_clients if c.get("id") and c.get("email", "").startswith("tg-")]
    if (len(clients) > 1 and owner) or any(not c.get("id") for c in clients):
        raise ValueError("invalid LTE client list")
    return clients


def build_config(clients: list[dict]) -> dict:
    return {
        "log": {"access": "none", "loglevel": "error"},
        "api": {"tag": "api", "listen": API_SOCKET,
                "services": ["StatsService", "HandlerService"]},
        "stats": {},
        "policy": {"levels": {"0": {
            "connIdle": 1800,
            "statsUserUplink": True,
            "statsUserDownlink": True,
        }}},
        "inbounds": [{
            "tag": "personal-lte", "listen": "127.0.0.1", "port": PORT,
            "protocol": "vless", "settings": {"clients": clients, "decryption": "none"},
            "streamSettings": {"network": "xhttp", "xhttpSettings": {
                "path": PATH, "mode": "packet-up", "uplinkHTTPMethod": "GET",
                "uplinkDataPlacement": "header", "uplinkDataKey": "data", "noSSEHeader": True,
                "scMaxEachPostBytes": 4096, "scMinPostsIntervalMs": 30,
                "serverMaxHeaderBytes": 32768,
            }},
        }],
        "routing": {
            "domainStrategy": "IPIfNonMatch",
            "rules": [{
                "type": "field",
                "ip": [
                    "geoip:private",
                    "127.0.0.0/8",
                    "::1/128",
                    "10.0.0.0/8",
                    "172.16.0.0/12",
                    "192.168.0.0/16",
                    "169.254.0.0/16",
                    "fc00::/7",
                    "fe80::/10",
                ],
                "outboundTag": "block",
            }],
        },
        "outbounds": [
            {"protocol": "freedom", "tag": "direct"},
            {"protocol": "blackhole", "tag": "block"},
        ],
    }


def main() -> None:
    allow_all = os.environ.get("DEYTT_LTE_ALLOW_ALL", "1").strip().lower() in ("1", "true", "yes")
    owner = None if allow_all else (os.environ.get("DEYTT_LTE_OWNER_TG_ID", "").strip() or None)
    try:
        clients = active_client(json.loads(SOURCE.read_text()), owner)
    except (OSError, ValueError, TypeError):
        if sys.argv[1:] == ["refresh"]:
            subprocess.run(["systemctl", "stop", "deytt-personal-lte.service"], check=False)
        raise
    wanted = build_config(clients)
    refresh = sys.argv[1:] == ["refresh"]
    if refresh and not RUNTIME.exists():
        return
    if not refresh and sys.argv[1:] != ["generate"]:
        raise ValueError("expected generate or refresh")
    RUNTIME.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=RUNTIME.parent, suffix=".json", delete=False) as f:
        temporary = Path(f.name)
        json.dump(wanted, f, separators=(",", ":"))
    try:
        if refresh:
            subprocess.run([sys.executable, str(GUARD), "--candidate", str(temporary), "--live", str(RUNTIME),
                            "--mode", "lte"], check=True, timeout=100)
            return
        subprocess.run(["/usr/local/bin/xray", "run", "-test", "-config", str(temporary)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        temporary.replace(RUNTIME)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
