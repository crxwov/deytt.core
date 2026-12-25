"""Тесты проверки адресов endpoint'а автоподбора."""

import socket

import pytest

from app.config import settings
from app.scripts import check_auto_pick_edges as checker


def test_auto_pick_endpoint_uses_shared_multi_edge_name():
    """XHTTP address and its dedicated vhost SNI are separate contracts."""
    assert settings.vpn_endpoint_host == "multi.deytt.space"
    assert settings.happ_auto_pick_host == "auto.deytt.space"
    assert settings.vless_tcp_tls_sni == settings.happ_auto_pick_host


def test_resolve_addresses_deduplicates_families(monkeypatch):
    records = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.1", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.1", 443)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 443, 0, 0)),
    ]
    monkeypatch.setattr(checker.socket, "getaddrinfo", lambda *a, **kw: records)

    assert checker.resolve_addresses("auto.example.com", 443) == [
        "203.0.113.1", "2001:db8::1",
    ]


def test_resolve_addresses_raises_on_dns_failure(monkeypatch):
    def fail(*args, **kwargs):
        raise socket.gaierror("no answer")

    monkeypatch.setattr(checker.socket, "getaddrinfo", fail)

    with pytest.raises(RuntimeError, match="dns lookup failed"):
        checker.resolve_addresses("auto.example.com", 443)


def test_check_endpoint_reports_every_address(monkeypatch):
    monkeypatch.setattr(
        checker, "resolve_addresses", lambda host, port: ["203.0.113.1", "203.0.113.2"]
    )
    attempts = []

    def fake_probe(address, port, sni, timeout, verify):
        attempts.append(address)
        if address.endswith(".2"):
            return False, "ConnectionResetError: reset by peer"
        return True, "tls=TLSv1.3 cn=auto.example.com"

    monkeypatch.setattr(checker, "probe_address", fake_probe)
    results = list(checker.check_endpoint("auto.example.com", 443, "auto.example.com"))

    assert [(address, ok) for address, ok, _ in results] == [
        ("203.0.113.1", True), ("203.0.113.2", False),
    ]
    # Мёртвый адрес проверяется с повтором, чтобы не реагировать на рестарт сервиса.
    assert attempts == ["203.0.113.1", "203.0.113.2", "203.0.113.2"]


def test_probe_target_follows_the_published_transport(monkeypatch):
    """На Reality клиент шлёт SNI маскируемого сайта, а не имя endpoint'а."""
    monkeypatch.setattr(settings, "vless_tcp_tls_endpoint_host", "auto.example.com")
    monkeypatch.setattr(settings, "auto_pick_transport", "reality")
    monkeypatch.setattr(settings, "auto_pick_public_port", 443)
    monkeypatch.setattr(settings, "auto_pick_reality_sni", "mask.example.com")
    assert checker.auto_pick_probe_target() == (
        "auto.example.com", 443, "mask.example.com",
    )

    monkeypatch.setattr(settings, "auto_pick_transport", "tcp_tls")
    monkeypatch.setattr(settings, "vless_tcp_tls_port", 9443)
    monkeypatch.setattr(settings, "vless_tcp_tls_sni", "auto.example.com")
    assert checker.auto_pick_probe_target() == (
        "auto.example.com", 9443, "auto.example.com",
    )

    # Обёрнутый транспорт публикуется на порту endpoint'а, SNI — имя endpoint'а:
    # handshake терминирует nginx, а не Xray.
    monkeypatch.setattr(settings, "auto_pick_transport", "ws")
    monkeypatch.setattr(settings, "auto_pick_public_port", 443)
    monkeypatch.setattr(settings, "vpn_endpoint_host", "multi.example.com")
    monkeypatch.setattr(settings, "happ_auto_pick_host", "auto.example.com")
    assert checker.auto_pick_probe_target() == (
        "multi.example.com", 443, "auto.example.com",
    )


def test_main_exits_non_zero_when_edge_is_broken(monkeypatch):
    monkeypatch.setattr(settings, "vless_tcp_tls_endpoint_host", "auto.example.com")
    monkeypatch.setattr(settings, "vless_tcp_tls_port", 443)
    monkeypatch.setattr(settings, "vless_tcp_tls_sni", "auto.example.com")
    monkeypatch.setattr(
        checker, "check_endpoint",
        lambda *args, **kwargs: iter([("203.0.113.1", True, "tls=TLSv1.3 cn=ok")]),
    )
    monkeypatch.setattr(checker.sys, "argv", ["check_auto_pick_edges"])
    assert checker.main() == 0

    monkeypatch.setattr(
        checker, "check_endpoint",
        lambda *args, **kwargs: iter([
            ("203.0.113.1", True, "ok"), ("203.0.113.2", False, "reset"),
        ]),
    )
    assert checker.main() == 1
