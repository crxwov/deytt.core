#!/usr/bin/env python3
"""Send persistent tunnel failure and recovery alerts from the laptop's probe feed."""

import argparse
import ipaddress
import json
import os
import socket
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from deytt_external_probe import (
    TUNNEL_HTTPS_FAILURE,
    TUNNEL_START_FAILURE,
    parse_subscription,
    request_json,
    request_text,
    subscription_uri_for_target,
)


PROBE_API = "http://127.0.0.1:8000/api/external-probe"
CHECK_GAP_SECONDS = 180
FAILURE_CONFIRM_COUNT = 15
FAILURE_CONFIRM_SECONDS = 900
TUNNEL_FAILURES = {
    "таймаут внешнего HTTPS / блокировка",  # Reports from older probe agents.
    TUNNEL_START_FAILURE,
    TUNNEL_HTTPS_FAILURE,
}


def addresses(host):
    ips = {ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, None)}
    return sorted(str(ip) for ip in ips if ip.is_global)


def events_for(rows, state, profiles, resolve=addresses):
    events = []
    resolved = {}
    for row in rows:
        status = row["state"]
        if row["kind"] != "subscription" or status not in {"ok", "error"}:
            continue
        key, observed = row["id"], row["observed_at"]
        if not observed:
            continue
        previous = state.get(key, {})
        seen = datetime.fromisoformat(observed)
        if previous and seen <= datetime.fromisoformat(previous["observed"]):
            continue
        if status == "error" and row.get("detail") not in TUNNEL_FAILURES:
            # A local engine or profile error interrupts a run of network failures.
            if previous and not previous["notified"]:
                state.pop(key)
            continue
        if status == "ok" and not previous.get("notified"):
            state.pop(key, None)
            continue
        uri = subscription_uri_for_target(row, profiles)
        if not uri:
            continue
        endpoint = urlsplit(uri)
        host = endpoint.hostname
        if not host or not (host == "deytt.space" or host.endswith(".deytt.space")):
            continue
        if host not in resolved:
            try:
                resolved[host] = resolve(host)
            except OSError:
                resolved[host] = []
        ips = resolved[host]
        if not ips:
            continue
        entrypoint = [host, endpoint.port or 443, ips]
        same = previous.get("entrypoint") == entrypoint
        notified = previous.get("notified")
        count = 0
        started = observed
        confirmed = False
        if status == "error":
            recent = same and (
                seen - datetime.fromisoformat(previous["observed"])
            ).total_seconds() <= CHECK_GAP_SECONDS
            if recent:
                started = previous.get("started") or previous["observed"]
                count = min(FAILURE_CONFIRM_COUNT, 1 + previous["count"])
            else:
                count = 1
            confirmed = (
                count >= FAILURE_CONFIRM_COUNT
                and (seen - datetime.fromisoformat(started)).total_seconds() >= FAILURE_CONFIRM_SECONDS
            )
        current = {
            "observed": observed,
            "started": started,
            "entrypoint": entrypoint,
            "count": count,
            "notified": notified,
        }
        label = unquote(endpoint.fragment).strip() or row["label"]
        line = f"{label} — {host}:{entrypoint[1]} · ip по dns: {', '.join(ips)}"
        if status == "ok" or (confirmed and notified != entrypoint):
            events.append((key, status, line, current))
        else:
            state[key] = current
    return events


def send_message(text):
    request = Request(
        f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage",
        data=json.dumps({
            "chat_id": os.environ["PROBE_ALERT_CHAT_ID"],
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        if not json.load(response).get("ok"):
            raise RuntimeError("Telegram rejected the message")


def run(state_file, send=send_message):
    token = os.environ["EXTERNAL_PROBE_TOKEN"]
    snapshot = request_json(PROBE_API + "/status", token)
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    candidates = [row for row in snapshot["rows"] if row["kind"] == "subscription" and (
        row["state"] == "error" or row["id"] in state
    )]
    if not candidates:
        return
    url = urlsplit(request_json(PROBE_API + "/config", token)["subscription_url"])
    if not url.path.startswith("/sub/token/"):
        raise ValueError("unexpected probe subscription path")
    profiles = parse_subscription(request_text("http://127.0.0.1:8000" + url.path + "?format=text"))
    events = events_for(candidates, state, profiles)
    try:
        for status, title in (
            ("error", "🔴 probe-host: туннель недоступен более 15 минут. проверьте маршрут и блокировку. если ip заблокирован, замените его."),
            ("ok", "🟢 probe-host: трафик через туннель восстановился."),
        ):
            selected = [event for event in events if event[1] == status]
            # Telegram limits each message to 4096 characters.
            for start in range(0, len(selected), 8):
                batch = selected[start:start + 8]
                send(title + "\n\n" + "\n".join(event[2] for event in batch))
                for key, _, _, current in batch:
                    if status == "error":
                        state[key] = {**current, "notified": current["entrypoint"]}
                    else:
                        state.pop(key, None)
    finally:
        temporary = state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(state), encoding="utf-8")
        temporary.replace(state_file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-file", type=Path, default=Path("/var/lib/deytt-vpn-alerts/state.json"))
    args = parser.parse_args()
    try:
        run(args.state_file)
    except Exception as exc:
        print(f"vpn alert check failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
