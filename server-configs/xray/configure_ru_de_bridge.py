#!/usr/bin/env python3
"""Apply the RU bridge hop and allowlist routing without replacing RU config.

The script is intentionally environment-driven: runtime keys and UUIDs never
belong in the repository or command-line arguments. It preserves Telegram and
other unrelated inbounds/routes, writes an atomic backup, validates the result,
and restarts Xray only after validation succeeds.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


MANAGED_INBOUND_TAGS = {"vless-ru", "trojan-ru", "ru-restricted-socks", "vless-ws"}
RESTRICTED_SOCKS_TAG = "ru-restricted-socks"
RESTRICTED_RULE_TAG = "ru-restricted-de-egress"
YOUTUBE_INBOUND_TAGS = MANAGED_INBOUND_TAGS | {"vless-auto-pick-reality"}
YOUTUBE_DIRECT_V4_TAG = "youtube-direct-ru-v4"
YOUTUBE_DIRECT_V6_TAG = "youtube-direct-ru-v6"
YOUTUBE_RULE_TAGS = {"ru-youtube-media-direct-v6", "ru-youtube-direct-v4"}
YOUTUBE_V6_DOMAINS = ["domain:googlevideo.com"]
YOUTUBE_V4_DOMAINS = [
    "domain:youtube.com",
    "domain:youtu.be",
    "domain:yt.be",
    "domain:youtube-nocookie.com",
    "domain:ytimg.com",
    "domain:ggpht.com",
    "full:youtubei.googleapis.com",
    "full:youtube.googleapis.com",
    "full:yt3.googleusercontent.com",
    "full:googleads.g.doubleclick.net",
    "full:ad.doubleclick.net",
    "full:pagead2.googlesyndication.com",
]


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is required")
    return value


def apply_bridge_config(
    config: dict,
    *,
    de_egress_host: str,
    service_uuid: str,
    reality_public_key: str = "",
    reality_server_name: str = "",
    reality_short_id: str = "",
    transport: str = "xhttp_tls",
    reality_port: int = 8443,
    transport_port: int = 443,
    transport_server_name: str = "",
    xhttp_path: str = "/api/v2/stream-events",
) -> dict:
    """Return a patched RU config while retaining non-managed settings."""
    if transport not in {"xhttp_tls", "reality"}:
        raise ValueError("RU-DE bridge transport must be xhttp_tls or reality")

    result = copy.deepcopy(config)
    outbounds = [item for item in result.get("outbounds", []) if item.get("tag") == "de-egress"]
    if len(outbounds) != 1:
        raise ValueError("exactly one de-egress VLESS outbound is required")

    outbound = outbounds[0]
    vnext = outbound.setdefault("settings", {}).setdefault("vnext", [])
    if len(vnext) != 1:
        raise ValueError("de-egress must have exactly one vnext target")
    vnext[0]["address"] = de_egress_host
    vnext[0]["port"] = int(reality_port if transport == "reality" else transport_port)
    users = vnext[0].setdefault("users", [])
    if len(users) != 1:
        raise ValueError("de-egress must have exactly one VLESS user")
    users[0]["id"] = service_uuid
    users[0]["encryption"] = "none"
    stream_settings = {
        "network": "xhttp",
        "security": "tls" if transport == "xhttp_tls" else "reality",
        "xhttpSettings": {
            "path": xhttp_path,
            "mode": "auto" if transport == "xhttp_tls" else "packet-up",
        },
    }
    if transport == "xhttp_tls":
        stream_settings["tlsSettings"] = {
            "serverName": transport_server_name or de_egress_host,
            "fingerprint": "firefox",
        }
    else:
        if not all((reality_public_key, reality_server_name, reality_short_id)):
            raise ValueError("Reality bridge requires public key, server name, and short ID")
        stream_settings["realitySettings"] = {
            "serverName": reality_server_name,
            "publicKey": reality_public_key,
            "shortId": reality_short_id,
            "fingerprint": "firefox",
        }
    outbound["streamSettings"] = stream_settings

    all_outbounds = result.setdefault("outbounds", [])
    existing_tags = {item.get("tag") for item in all_outbounds if isinstance(item, dict)}
    for tag, strategy in (
        (YOUTUBE_DIRECT_V4_TAG, "UseIPv4"),
        (YOUTUBE_DIRECT_V6_TAG, "UseIPv6"),
    ):
        if tag not in existing_tags:
            all_outbounds.append({
                "tag": tag,
                "protocol": "freedom",
                "streamSettings": {"sockopt": {"domainStrategy": strategy}},
            })

    routing = result.setdefault("routing", {})
    routing["domainStrategy"] = "IPIfNonMatch"
    preserved = []
    for rule in routing.get("rules", []):
        if rule.get("ruleTag") in YOUTUBE_RULE_TAGS | {RESTRICTED_RULE_TAG}:
            continue
        inbound_tags = set(rule.get("inboundTag", []))
        if inbound_tags & MANAGED_INBOUND_TAGS and rule.get("outboundTag") == "de-egress":
            continue
        if (
            inbound_tags & MANAGED_INBOUND_TAGS
            and rule.get("outboundTag") == "direct"
            and "geoip:ru" in rule.get("ip", [])
        ):
            continue
        preserved.append(rule)

    youtube_v6_rule = {
        "type": "field",
        "ruleTag": "ru-youtube-media-direct-v6",
        "inboundTag": sorted(YOUTUBE_INBOUND_TAGS),
        "domain": list(YOUTUBE_V6_DOMAINS),
        "outboundTag": YOUTUBE_DIRECT_V6_TAG,
    }
    youtube_v4_rule = {
        "type": "field",
        "ruleTag": "ru-youtube-direct-v4",
        "inboundTag": sorted(YOUTUBE_INBOUND_TAGS),
        "domain": list(YOUTUBE_V4_DOMAINS),
        "outboundTag": YOUTUBE_DIRECT_V4_TAG,
    }
    restricted_fallback_rule = {
        "type": "field",
        "ruleTag": RESTRICTED_RULE_TAG,
        "inboundTag": [RESTRICTED_SOCKS_TAG],
        "outboundTag": "de-egress",
    }
    result["routing"]["rules"] = preserved + [
        youtube_v6_rule,
        youtube_v4_rule,
        restricted_fallback_rule,
    ]
    return result


def _validate(config_path: Path) -> None:
    subprocess.run(
        ["/usr/local/bin/xray", "run", "-test", "-config", str(config_path)],
        check=True,
        timeout=20,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("/usr/local/etc/xray/config.json"))
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()

    transport = os.environ.get("RU_DE_BRIDGE_TRANSPORT", "xhttp_tls").strip().lower()
    reality_port = int(os.environ.get("VLESS_REALITY_PORT", "8443"))
    transport_port = int(os.environ.get("DE_EGRESS_PORT", "443"))
    config = json.loads(args.config.read_text(encoding="utf-8"))
    reality_public_key = os.environ.get("VLESS_REALITY_PUBLIC_KEY", "").strip()
    reality_server_name = os.environ.get("VLESS_REALITY_SERVER_NAME", "").strip()
    reality_short_id = os.environ.get("VLESS_REALITY_SHORT_ID", "").strip()
    if transport == "reality":
        reality_public_key = _required_env("VLESS_REALITY_PUBLIC_KEY")
        reality_server_name = _required_env("VLESS_REALITY_SERVER_NAME")
        reality_short_id = _required_env("VLESS_REALITY_SHORT_ID")
    patched = apply_bridge_config(
        config,
        de_egress_host=_required_env("DE_EGRESS_HOST"),
        reality_public_key=reality_public_key,
        reality_server_name=reality_server_name,
        reality_short_id=reality_short_id,
        service_uuid=_required_env("RU_DE_SERVICE_UUID"),
        transport=transport,
        reality_port=reality_port,
        transport_port=transport_port,
        transport_server_name=os.environ.get("DE_EGRESS_SNI", "").strip(),
        xhttp_path=os.environ.get("VLESS_XHTTP_PATH", "/api/v2/stream-events"),
    )

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".json", dir=args.config.parent, delete=False,
    ) as handle:
        json.dump(patched, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
        candidate = Path(handle.name)
    try:
        _validate(candidate)
        backup = args.backup or args.config.with_suffix(args.config.suffix + ".pre-ru-de-bridge")
        shutil.copy2(args.config, backup)
        os.replace(candidate, args.config)
        subprocess.run(["systemctl", "restart", "xray"], check=True, timeout=20)
        subprocess.run(["systemctl", "is-active", "--quiet", "xray"], check=True, timeout=10)
    finally:
        candidate.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
