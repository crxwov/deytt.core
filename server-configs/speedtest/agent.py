#!/usr/bin/env python3
"""Small CORS-safe per-edge browser speed-test agent.

It deliberately contains no VPN configuration and listens only on loopback.
Nginx publishes it under /speedtest/ for the public edge hostname.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


ALLOWED_ORIGIN = "https://deytt.space"
CHUNK = b"d" * (64 * 1024)
MAX_DOWNLOAD_SECONDS = 12
MAX_UPLOAD_BYTES = 16 * 1024 * 1024
MAX_UPLOAD_WORKERS = 8
MAX_ACTIVE_PER_IP = {"download": 1, "upload": MAX_UPLOAD_WORKERS}


class Gate:
    """Bound expensive measurements without serializing upload test streams."""

    def __init__(self) -> None:
        self._active: dict[tuple[str, str], int] = {}
        self._lock = threading.Lock()

    def acquire(self, client_ip: str, operation: str) -> bool:
        key = (client_ip, operation)
        with self._lock:
            active = self._active.get(key, 0)
            if active >= MAX_ACTIVE_PER_IP[operation]:
                return False
            self._active[key] = active + 1
            return True

    def release(self, client_ip: str, operation: str) -> None:
        key = (client_ip, operation)
        with self._lock:
            active = self._active.get(key, 1) - 1
            if active > 0:
                self._active[key] = active
            else:
                self._active.pop(key, None)


GATE = Gate()


class SpeedTestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Requests are high-frequency and contain no useful operational signal.
        return

    def _origin_is_allowed(self) -> bool:
        return self.headers.get("Origin") == ALLOWED_ORIGIN

    def _client_identity(self) -> str:
        """Use the address forwarded by the trusted local nginx proxy.

        ``client_address`` is always 127.0.0.1 here, which accidentally made the
        per-client gate global for every visitor. The agent listens on loopback,
        so X-Real-IP can only be supplied by the local reverse proxy.
        """
        forwarded = self.headers.get("X-Real-IP", "").strip()
        return forwarded or self.client_address[0]

    def _headers(
        self,
        status: HTTPStatus,
        *,
        content_type: str | None = None,
        length: int | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Cache-Control", "no-store, no-transform")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Vary", "Origin")
        if self._origin_is_allowed():
            self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGIN)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "content-type")
            self.send_header("Access-Control-Max-Age", "600")
        if content_type:
            self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not self._origin_is_allowed():
            self._headers(HTTPStatus.FORBIDDEN, length=0)
            return
        self._headers(HTTPStatus.NO_CONTENT, length=0)

    def do_HEAD(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] == "/speedtest/ping":
            self._headers(HTTPStatus.NO_CONTENT, length=0)
            return
        self._headers(HTTPStatus.NOT_FOUND, length=0)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/speedtest/ping":
            self._headers(HTTPStatus.NO_CONTENT, length=0)
            return
        if path == "/speedtest/capabilities":
            if not self._origin_is_allowed():
                self._headers(HTTPStatus.FORBIDDEN, length=0)
                return
            payload = json.dumps({"upload_bytes": MAX_UPLOAD_BYTES, "upload_workers": MAX_UPLOAD_WORKERS}).encode("ascii")
            self._headers(HTTPStatus.OK, content_type="application/json", length=len(payload))
            self.wfile.write(payload)
            return
        if path != "/speedtest/download" or not self._origin_is_allowed():
            self._headers(HTTPStatus.NOT_FOUND, length=0)
            return
        client_ip = self._client_identity()
        if not GATE.acquire(client_ip, "download"):
            self._headers(HTTPStatus.TOO_MANY_REQUESTS, length=0)
            return
        try:
            self._headers(HTTPStatus.OK, content_type="application/octet-stream")
            deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS
            while time.monotonic() < deadline:
                self.wfile.write(CHUNK)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            GATE.release(client_ip, "download")

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/speedtest/upload" or not self._origin_is_allowed():
            self._headers(HTTPStatus.NOT_FOUND, length=0)
            return
        try:
            content_length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            content_length = -1
        if content_length < 0 or content_length > MAX_UPLOAD_BYTES:
            self._headers(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, length=0)
            return
        client_ip = self._client_identity()
        if not GATE.acquire(client_ip, "upload"):
            self._headers(HTTPStatus.TOO_MANY_REQUESTS, length=0)
            return
        try:
            remaining = content_length
            while remaining:
                chunk = self.rfile.read(min(64 * 1024, remaining))
                if not chunk:
                    self._headers(HTTPStatus.BAD_REQUEST, length=0)
                    return
                remaining -= len(chunk)
            self._headers(HTTPStatus.NO_CONTENT, length=0)
        finally:
            GATE.release(client_ip, "upload")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8098)
    args = parser.parse_args()
    ThreadingHTTPServer((args.host, args.port), SpeedTestHandler).serve_forever()


if __name__ == "__main__":
    main()
