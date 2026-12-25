#!/usr/bin/env python3
"""Small stateful UDP relay for Hysteria ingress fallbacks."""

from __future__ import annotations

import argparse
import selectors
import socket
import time
from dataclasses import dataclass


MAX_DATAGRAM_SIZE = 65_535
MAX_SESSIONS = 4_096


@dataclass
class Session:
    socket: socket.socket
    touched_at: float


def _listener(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    listener = socket.socket(family, socket.SOCK_DGRAM)
    if family == socket.AF_INET6:
        listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((host, port))
    listener.setblocking(False)
    return listener


def _upstream(host: str, port: int) -> tuple[str, int]:
    return socket.getaddrinfo(
        host, port, socket.AF_INET, socket.SOCK_DGRAM,
    )[0][4]


def run_relay(
    listen_host: str,
    listen_port: int,
    upstream_host: str,
    upstream_port: int,
    idle_timeout: float,
) -> None:
    listener = _listener(listen_host, listen_port)
    destination = _upstream(upstream_host, upstream_port)
    selector = selectors.DefaultSelector()
    selector.register(listener, selectors.EVENT_READ, None)
    sessions: dict[tuple, Session] = {}
    reverse: dict[socket.socket, tuple] = {}

    def close_session(client: tuple) -> None:
        session = sessions.pop(client, None)
        if session is None:
            return
        reverse.pop(session.socket, None)
        selector.unregister(session.socket)
        session.socket.close()

    while True:
        now = time.monotonic()
        for key, _ in selector.select(timeout=1.0):
            if key.fileobj is listener:
                data, client = listener.recvfrom(MAX_DATAGRAM_SIZE)
                session = sessions.get(client)
                if session is None:
                    if len(sessions) >= MAX_SESSIONS:
                        oldest = min(
                            sessions, key=lambda item: sessions[item].touched_at,
                        )
                        close_session(oldest)
                    peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    peer.connect(destination)
                    peer.setblocking(False)
                    session = Session(peer, now)
                    sessions[client] = session
                    reverse[peer] = client
                    selector.register(peer, selectors.EVENT_READ, client)
                try:
                    session.socket.send(data)
                except BlockingIOError:
                    pass
                session.touched_at = now
                continue

            peer = key.fileobj
            client = reverse.get(peer)
            if client is None:
                continue
            try:
                data = peer.recv(MAX_DATAGRAM_SIZE)
                listener.sendto(data, client)
                sessions[client].touched_at = now
            except (BlockingIOError, ConnectionRefusedError):
                continue

        for client, session in list(sessions.items()):
            if now - session.touched_at > idle_timeout:
                close_session(client)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen-host", default="::")
    parser.add_argument("--listen-port", type=int, default=9443)
    parser.add_argument("--upstream-host", required=True)
    parser.add_argument("--upstream-port", type=int, default=8443)
    parser.add_argument("--idle-timeout", type=float, default=60.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_relay(
        args.listen_host,
        args.listen_port,
        args.upstream_host,
        args.upstream_port,
        args.idle_timeout,
    )


if __name__ == "__main__":
    main()
