"""Tests for AWG CIDR allocation and DB-first race-safe provisioning."""

from __future__ import annotations

import asyncio

import pytest

from app import awg_config, awg_quota


def test_allocate_free_awg_ip_handles_24_and_larger_cidr():
    used_24 = {f"10.8.0.{i}" for i in range(2, 255)}
    assert awg_config.allocate_free_awg_ip(used_24, subnet_cidr="10.8.0.1/24") is None
    used_24.remove("10.8.0.42")
    assert awg_config.allocate_free_awg_ip(used_24, subnet_cidr="10.8.0.1/24") == "10.8.0.42"

    # /22 allows more than 253 clients without hitting the old range(2, 255) ceiling.
    used_22 = {f"10.8.0.{i}" for i in range(2, 256)}
    next_ip = awg_config.allocate_free_awg_ip(used_22, subnet_cidr="10.8.0.1/22")
    assert next_ip == "10.8.1.0"


@pytest.mark.asyncio
async def test_create_awg_client_serializes_concurrent_allocations(monkeypatch):
    rows: list[tuple[str, str]] = []
    add_calls: list[tuple[str, str]] = []
    counter = 0

    class FakeDb:
        async def execute(self, sql, params=()):
            if "INSERT INTO clients" in sql:
                # params: (name, cfg, pub, ip, ts, ts, tg_id)
                rows.append((params[3], params[1]))
            elif "UPDATE clients SET is_active=0" in sql:
                pass
            return None

        async def commit(self):
            return None

    async def fake_generate(_name, _d):
        nonlocal counter
        await asyncio.sleep(0.01)
        used = {ip for ip, _ in rows}
        ip = awg_config.allocate_free_awg_ip(used, subnet_cidr="10.8.0.1/24")
        counter += 1
        pub = f"{chr(65 + (counter % 20)) * 43}="
        return f"[Interface]\nAddress = {ip}/32\n", pub, ip

    async def fake_add_peer(pub, ip):
        add_calls.append((pub, ip))
        return True

    monkeypatch.setattr(awg_quota.protocols, "generate_amneziawg", fake_generate)
    monkeypatch.setattr(awg_quota.protocols, "add_awg_peer", fake_add_peer)
    monkeypatch.setattr(awg_quota.protocols, "awg_config_to_vpn_key", lambda *_a: "vpn://ok")

    db = FakeDb()
    results = await asyncio.gather(
        awg_quota._create_awg_client(db, 100),
        awg_quota._create_awg_client(db, 101),
    )
    assert len(results) == 2
    ips = [ip for _, ip in add_calls]
    assert len(set(ips)) == 2


@pytest.mark.asyncio
async def test_create_awg_client_deactivates_db_row_when_peer_add_fails(monkeypatch):
    events: list[str] = []

    class FakeDb:
        async def execute(self, sql, params=()):
            if "INSERT INTO clients" in sql:
                events.append("insert")
            elif "UPDATE clients SET is_active=0" in sql:
                events.append("deactivate")
            return None

        async def commit(self):
            events.append("commit")

    async def fake_generate(_name, _d):
        return "[Interface]\nAddress = 10.8.0.2/32\n", "A" * 43 + "=", "10.8.0.2"

    async def fake_add_peer(_pub, _ip):
        events.append("add_peer")
        return False

    monkeypatch.setattr(awg_quota.protocols, "generate_amneziawg", fake_generate)
    monkeypatch.setattr(awg_quota.protocols, "add_awg_peer", fake_add_peer)

    with pytest.raises(RuntimeError):
        await awg_quota._create_awg_client(FakeDb(), 100)
    assert events == ["insert", "commit", "add_peer", "deactivate", "commit"]
