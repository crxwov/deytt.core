"""Correlate control-plane requests and VPN counter deltas without raw credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("vpn.diagnostics")
_ROUTE = re.compile(r"^/(sub|amnezia)/token/([^/]{1,200})(?:/(add|open|config))?/?$")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,128}")
_HWID = re.compile(r"[A-Za-z0-9=_:.-]{6,128}")
_HAPP_VERSION = re.compile(r"\bhapp[ /_-]*(\d{1,3}(?:\.\d{1,4}){1,3})(?![\d.])")
_PLATFORMS = {"android", "ios", "windows", "linux", "macos", "tvos"}


def key_fingerprint(token: object) -> str | None:
    if isinstance(token, str) and _TOKEN.fullmatch(token):
        return hashlib.sha256(token.encode("ascii")).hexdigest()[:16]
    return None


def mark_vpn_outcome(request: Request, outcome: str, *, token: object = None) -> None:
    event = getattr(request.state, "vpn_diagnostic", None)
    if event is not None:
        event["outcome"] = outcome
        if token is not None:
            event["key_ref"] = key_fingerprint(token)


def log_vpn_traffic(token: object, client_id: int, source: str, rx_bytes: int, tx_bytes: int) -> None:
    protocol = source.partition(":")[0]
    if protocol == "xray":
        protocol = "trojan" if source.endswith(":trojan") else "vless"
    logger.info(
        "%s",
        json.dumps({
            "event": "traffic",
            "key_ref": key_fingerprint(token),
            "client_id": client_id,
            "protocol": protocol if protocol in {"vless", "trojan", "hysteria", "awg"} else "other",
            "source_ref": hashlib.sha256(source.encode()).hexdigest()[:16],
            "rx_bytes": rx_bytes,
            "tx_bytes": tx_bytes,
        }, separators=(",", ":")),
    )


def _subscription_event(request: Request, route: re.Match[str]) -> dict:
    group, token, action = route.groups()
    headers = request.headers
    ua = headers.get("user-agent", "").lower()[:160]
    platform = (headers.get("x-device-os") or headers.get("device-os") or "").strip().lower()
    fmt = request.query_params.get("format", "auto")
    version = _HAPP_VERSION.search(ua)
    client = "happ" if "happ" in ua else "other"
    if headers.get("x-deytt-client") == "deytt-connect":
        client = "connect"
    hwid = (headers.get("x-hwid") or headers.get("hwid") or request.query_params.get("hwid", "")).strip("{}")
    event = {
        "event": "subscription" if group == "sub" else "amnezia",
        "action": action or "fetch",
        "key_ref": key_fingerprint(token),
        "client": client,
        "platform": platform if platform in _PLATFORMS else "unknown",
        "format": fmt if fmt in {"auto", "text", "hysteria", "singbox", "openflux"} else "other",
        "hwid_present": bool(_HWID.fullmatch(hwid)),
    }
    if version:
        event["app_version"] = version[1]
    if event["key_ref"] and event["hwid_present"]:
        event["device_ref"] = hmac.new(token.encode(), b"vpn-device:" + hwid.encode(), "sha256").hexdigest()[:16]
    return event


class VpnDiagnosticsMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        route = _ROUTE.fullmatch(path) if scope["method"] in {"GET", "HEAD"} else None
        if path == "/api/hysteria-auth" and scope["method"] == "POST":
            event = {"event": "hysteria_auth"}
        elif route:
            event = _subscription_event(Request(scope), route)
        else:
            await self.app(scope, receive, send)
            return

        request_id = Request(scope).headers.get("x-request-id", "")
        if re.fullmatch(r"[a-f0-9]{32}", request_id):
            event["request_id"] = request_id
        scope.setdefault("state", {})["vpn_diagnostic"] = event
        started = time.monotonic()
        event.update(status=None, bytes=0, complete=False)

        async def observe(message: Message) -> None:
            await send(message)
            if message["type"] == "http.response.start":
                event["status"] = message["status"]
                event["headers_ms"] = round((time.monotonic() - started) * 1000)
                for name, value in message.get("headers", []):
                    if name == b"x-deytt-device-blocked" and value == b"1":
                        event["outcome"] = "device_blocked"
                    elif name == b"routing":
                        event["routing_ref"] = hashlib.sha256(value).hexdigest()[:16]
            elif message["type"] == "http.response.body":
                event["bytes"] += len(message.get("body", b""))
                event["complete"] = not message.get("more_body", False)

        try:
            await self.app(scope, receive, observe)
        finally:
            if not event["complete"]:
                event["outcome"] = "interrupted"
            elif "outcome" not in event:
                event["outcome"] = "served" if event["status"] < 400 else "http_error"
            event["duration_ms"] = round((time.monotonic() - started) * 1000)
            logger.info("%s", json.dumps(event, separators=(",", ":")))
