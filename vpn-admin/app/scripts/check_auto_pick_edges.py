#!/usr/bin/env python3
"""Проверка всех адресов endpoint'а автоподбора.

Подписка отдаёт одно имя с несколькими A/AAAA-записями, и клиент выбирает адрес
сам. Достаточно одного края без listener на 443, чтобы часть пользователей
увидела n/a в профиле «🇪🇺 автоподбор». Поэтому проверяем каждый резолвящийся
адрес, а не только первый.

Проба делает TLS handshake с SNI, который реально видит сеть при выбранном
AUTO_PICK_TRANSPORT: для xhttp адресом является общий VPN endpoint, а SNI —
выделенное имя vhost; для tcp_tls используется raw endpoint; для REALITY — SNI
маскируемого сайта.

Запуск с центрального узла:
    python3 -m app.scripts.check_auto_pick_edges
"""

from __future__ import annotations

import argparse
import socket
import ssl
import sys
from typing import Iterable

from app.config import settings


def resolve_addresses(host: str, port: int) -> list[str]:
    """Вернуть уникальные адреса, на которые резолвится endpoint (v4 и v6)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise RuntimeError(f"dns lookup failed for {host}: {exc}") from exc
    addresses: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if address not in addresses:
            addresses.append(address)
    return addresses


def probe_address(
    address: str, port: int, sni: str, timeout: float, verify: bool
) -> tuple[bool, str]:
    """Выполнить TLS handshake и вернуть CN сертификата либо причину отказа."""
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((address, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=sni) as tls:
                subject = dict(
                    pair[0] for pair in tls.getpeercert().get("subject", ())
                ) if verify else {}
                common_name = str(subject.get("commonName", "")) or "-"
                return True, f"tls={tls.version()} cn={common_name}"
    except ssl.SSLCertVerificationError as exc:
        return False, f"certificate verification failed: {exc.verify_message or exc}"
    except (OSError, ssl.SSLError) as exc:
        # Сервер без TCP+TLS listener'а рвёт соединение ещё до handshake.
        return False, f"{type(exc).__name__}: {exc}"


def check_endpoint(
    host: str, port: int, sni: str, *, timeout: float = 10.0,
    attempts: int = 2, verify: bool = True,
) -> Iterable[tuple[str, bool, str]]:
    """Проверить каждый адрес endpoint'а; повтор нужен из-за кратких рестартов."""
    for address in resolve_addresses(host, port):
        result = (False, "not attempted")
        for _ in range(max(1, attempts)):
            result = probe_address(address, port, sni, timeout, verify)
            if result[0]:
                break
        yield address, result[0], result[1]


def auto_pick_probe_target() -> tuple[str, int, str]:
    """Вернуть (host, port, sni) строки автоподбора с учётом транспорта.

    На Reality клиент шлёт SNI маскируемого сайта, а не имя endpoint'а: проверять
    нужно именно его, иначе handshake уйдёт в default-маршрут nginx и упадёт на
    верификации сертификата, даже когда listener жив.

    На xhttp общий endpoint обслуживает nginx на публичном порту, а auto-pick
    vhost выбирается отдельным SNI. На tcp_tls используется raw endpoint.
    """
    transport = (settings.auto_pick_transport or "").strip().lower()
    if transport in {"xhttp", "ws"}:
        host = (settings.vpn_endpoint_host or settings.happ_auto_pick_host).strip()
        return host, int(settings.auto_pick_public_port), (
            settings.happ_auto_pick_host.strip() or host
        )

    host = (settings.vless_tcp_tls_endpoint_host or settings.happ_auto_pick_host).strip()
    if transport == "reality":
        return host, int(settings.auto_pick_public_port), (
            settings.auto_pick_reality_sni.strip() or host
        )
    if transport == "tcp_tls":
        return host, int(settings.vless_tcp_tls_port), (
            settings.vless_tcp_tls_sni or host
        ).strip()
    return host, int(settings.auto_pick_public_port), host


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="", help="endpoint (по умолчанию из настроек)")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--sni", default="", help="SNI handshake (по умолчанию из настроек)")
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument(
        "--insecure", action="store_true",
        help="не проверять цепочку сертификата (для отладки DNS/роутинга)",
    )
    args = parser.parse_args()

    default_host, default_port, default_sni = auto_pick_probe_target()
    host = (args.host or default_host).strip()
    port = args.port or default_port
    sni = (args.sni or default_sni).strip()
    if not host:
        print("auto_pick_edges=invalid reason=endpoint host is not configured", file=sys.stderr)
        return 2

    failures = 0
    total = 0
    for address, ok, detail in check_endpoint(
        host, port, sni, timeout=args.timeout, attempts=args.attempts,
        verify=not args.insecure,
    ):
        total += 1
        failures += 0 if ok else 1
        print(f"auto_pick_edge address={address} port={port} {'ok' if ok else 'fail'} {detail}")

    if failures:
        print(
            f"auto_pick_edges=invalid ok={total - failures} fail={failures} "
            f"(каждый адрес {host} обязан отдавать TCP+TLS)",
            file=sys.stderr,
        )
        return 1
    if not total:
        print(f"auto_pick_edges=invalid reason=no addresses for {host}", file=sys.stderr)
        return 1
    print(f"auto_pick_edges=ok addresses={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
