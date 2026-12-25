"""Small, rate-limited browser speed diagnostics for the public site."""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Iterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from app.security import get_client_ip


router = APIRouter()

# Public hostnames are resolved at runtime; raw server addresses are never sent
# to the browser or committed into the site.
EDGE_LOCATIONS = {
    "nl": ("амстердам", "multi.deytt.space"),
    "de": ("франкфурт", "de.deytt.space"),
    "fi": ("хельсинки", "fl.deytt.space"),
    "ru": ("санкт-петербург", "ru.deytt.space"),
}
DOWNLOAD_BYTES = 2 * 1024 * 1024
UPLOAD_LIMIT_BYTES = 768 * 1024
CHUNK_SIZE = 64 * 1024
RATE_LIMIT_SECONDS = 30
_download_attempts: dict[str, float] = {}


def _resolve_host_ips(hostname: str) -> frozenset[str]:
    try:
        return frozenset(item[4][0] for item in socket.getaddrinfo(hostname, None))
    except OSError:
        return frozenset()


def identify_edge_ip(client_ip: str) -> tuple[str, str] | None:
    """Return a public location label if the request arrives from an edge."""
    try:
        normalized = str(ipaddress.ip_address(client_ip))
    except ValueError:
        return None
    for code, (city, hostname) in EDGE_LOCATIONS.items():
        if normalized in _resolve_host_ips(hostname):
            return code, city
    return None


def _payload() -> Iterator[bytes]:
    chunk = b"d" * CHUNK_SIZE
    remaining = DOWNLOAD_BYTES
    while remaining:
        part = min(remaining, CHUNK_SIZE)
        yield chunk[:part]
        remaining -= part


@router.get("/speed/connection", include_in_schema=False)
async def speed_connection(request: Request):
    match = identify_edge_ip(get_client_ip(request))
    if not match:
        return JSONResponse({"vpn": None}, headers={"Cache-Control": "no-store"})
    code, city = match
    return JSONResponse(
        {"vpn": {"code": code, "city": city}},
        headers={"Cache-Control": "no-store"},
    )


def _evict_attempts(
    store: dict[str, float],
    now: float,
    ttl: float = RATE_LIMIT_SECONDS,
    max_entries: int = 500,
) -> None:
    if len(store) <= max_entries:
        return
    expired = [key for key, ts in store.items() if now - ts >= ttl]
    for key in expired:
        store.pop(key, None)
    if len(store) > max_entries:
        overflow = len(store) - max_entries
        for key, _ in sorted(store.items(), key=lambda item: item[1])[:overflow]:
            store.pop(key, None)


def allow_speed_test(
    key: str, min_interval_seconds: float = RATE_LIMIT_SECONDS
) -> bool:
    now = time.monotonic()
    previous = _download_attempts.get(key)
    if previous is not None and now - previous < min_interval_seconds:
        return False
    _download_attempts[key] = now
    _evict_attempts(_download_attempts, now, min_interval_seconds)
    return True


@router.get("/speed/measure/download", include_in_schema=False)
async def speed_download(request: Request):
    client_ip = get_client_ip(request)
    if not allow_speed_test(client_ip, RATE_LIMIT_SECONDS):
        raise HTTPException(status_code=429, detail="measurement cooldown")
    return StreamingResponse(
        _payload(),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "Content-Length": str(DOWNLOAD_BYTES)},
    )


@router.post("/speed/measure/upload", include_in_schema=False)
async def speed_upload(request: Request):
    client_ip = get_client_ip(request)
    if not allow_speed_test(f"up:{client_ip}", RATE_LIMIT_SECONDS):
        raise HTTPException(status_code=429, detail="measurement cooldown")
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > UPLOAD_LIMIT_BYTES:
            raise HTTPException(status_code=413, detail="measurement payload too large")
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
