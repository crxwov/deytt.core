"""Юниты съёма AWG-наблюдений (регресс 2026-09-15: wireguard-клиент,
«проглоченный» hysteria-владельцем, терял байты AmneziaWG)."""

import asyncio
import hashlib
from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from app.usage_tracker import SNAPSHOT_INTERVAL_SECONDS, UsageTracker, _apply_awg_observation


class _EmptyConnection:
    def __init__(self, profile_rows=(), client_rows=(), traffic_delta=(0, 0), fail_bucket=False):
        self.profile_rows = profile_rows
        self.client_rows = client_rows
        self.traffic_delta = traffic_delta
        self.fail_bucket = fail_bucket
        self.executed = []

    def transaction(self):
        return _RecordingTransaction(self)

    async def fetch(self, query, *_args):
        if "FROM obfuscation_profiles" in query:
            if "is_active = TRUE" in query:
                return [row for row in self.profile_rows if row.get("is_active", True)]
            return self.profile_rows
        if "SELECT c.id, c.name, c.type" in query:
            return self.client_rows
        return []

    async def execute(self, query, *args):
        self.executed.append((query, args))
        if self.fail_bucket and "INSERT INTO traffic_usage_buckets" in query:
            raise RuntimeError("bucket insert failed")

    async def fetchrow(self, query, *args):
        self.executed.append((query, args))
        if "INSERT INTO client_traffic_counters" in query:
            return {"last_rx_delta": self.traffic_delta[0], "last_tx_delta": self.traffic_delta[1]}
        return None


class _RecordingTransaction:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        self.start = len(self.connection.executed)

    async def __aexit__(self, exc_type, *_args):
        if exc_type is not None:
            del self.connection.executed[self.start:]
        return False


class _EmptyPool:
    def __init__(self, profile_rows=(), client_rows=(), traffic_delta=(0, 0), fail_bucket=False):
        self.profile_rows = profile_rows
        self.client_rows = client_rows
        self.traffic_delta = traffic_delta
        self.fail_bucket = fail_bucket
        self.connections = []

    def acquire(self):
        return self

    async def __aenter__(self):
        connection = _EmptyConnection(
            self.profile_rows, self.client_rows, self.traffic_delta, self.fail_bucket
        )
        self.connections.append(connection)
        return connection

    async def __aexit__(self, *_args):
        return False


def test_usage_snapshot_freshness_expires_after_three_intervals(monkeypatch):
    now = [100.0]
    tracker = UsageTracker()
    monkeypatch.setattr("app.usage_tracker.time.monotonic", lambda: now[0])

    assert not tracker.has_fresh_snapshot()
    tracker._last_snapshot_succeeded = True
    tracker._last_snapshot_monotonic = now[0] - 3 * SNAPSHOT_INTERVAL_SECONDS
    assert tracker.has_fresh_snapshot()

    now[0] += 0.1
    assert not tracker.has_fresh_snapshot()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_health",
    [
        {"awg": False, "hysteria": False, "hysteria_online": False, "xray": False},
        {"awg": False, "hysteria": True, "hysteria_online": True, "xray": True},
        {"awg": True, "hysteria": True, "hysteria_online": True, "xray": False},
        {"awg": True, "hysteria": False, "hysteria_online": True, "xray": True},
        {"awg": True, "hysteria": True, "hysteria_online": False, "xray": True},
    ],
)
async def test_snapshot_with_incomplete_protocol_sources_is_not_fresh(monkeypatch, source_health):
    import app.usage_tracker as usage_module
    from app._protocols.stats import StatsResult

    tracker = UsageTracker()
    collectors = {}
    expected_hysteria_ports = set(range(9999, 10009))
    for name, source in (
        ("get_live_stats", "awg"),
        ("get_hysteria_stats", "hysteria"),
        ("get_hysteria_online_clients", "hysteria_online"),
        ("get_xray_stats", "xray"),
    ):
        result = StatsResult({}, source_health[source])
        if source in ("hysteria", "hysteria_online"):
            result.available_ports = expected_hysteria_ports if source_health[source] else set()
        collectors[name] = AsyncMock(return_value=result)
        monkeypatch.setattr(usage_module.protocols, name, collectors[name])

    monkeypatch.setattr(
        usage_module.db,
        "_pool",
        _EmptyPool(profile_rows=[{"port": 8443}, {"port": 8445}]),
    )
    await tracker.snapshot()

    assert collectors["get_hysteria_stats"].await_args.args == (expected_hysteria_ports,)
    assert collectors["get_hysteria_online_clients"].await_args.args == (expected_hysteria_ports,)
    assert tracker.last_snapshot_at is None
    assert not tracker.has_fresh_snapshot()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("profile_rows", "runtime_port"),
    [([{"port": 8452, "is_active": False}], 10008), ([], 10007)],
    ids=("disabled-profile", "deleted-profile"),
)
async def test_snapshot_counts_running_hysteria_without_active_profile(
    monkeypatch, profile_rows, runtime_port
):
    import app.usage_tracker as usage_module
    from app._protocols.stats import StatsResult

    tracker = UsageTracker()
    runtime_id = "hysteria_alice_1"
    expected_probe_ports = set(range(9999, 10009))
    client = {
        "id": 1, "name": "alice", "type": "hysteria", "config": "",
        "client_pubkey": None, "ip_address": None, "tg_id": None,
        "username": "", "sub_token": "",
    }
    pool = _EmptyPool(profile_rows=profile_rows, client_rows=[client])
    monkeypatch.setattr(usage_module.db, "_pool", pool)

    hysteria = StatsResult(
        {runtime_id: {
            "sources": {f"hysteria:{runtime_port}": {"rx_bytes": 1234, "tx_bytes": 5678}},
            "rx_bytes": 1234,
            "tx_bytes": 5678,
        }},
        False,
    )
    hysteria.available_ports = {runtime_port}
    online = StatsResult({runtime_id: 1}, False)
    online.available_ports = {runtime_port}
    live = StatsResult({}, True)
    xray = StatsResult({}, True)
    collectors = {
        "get_live_stats": AsyncMock(return_value=live),
        "get_hysteria_stats": AsyncMock(return_value=hysteria),
        "get_hysteria_online_clients": AsyncMock(return_value=online),
        "get_xray_stats": AsyncMock(return_value=xray),
    }
    for name, collector in collectors.items():
        monkeypatch.setattr(usage_module.protocols, name, collector)

    totals = await tracker.snapshot()

    assert collectors["get_hysteria_stats"].await_args.args == (expected_probe_ports,)
    assert collectors["get_hysteria_online_clients"].await_args.args == (expected_probe_ports,)
    assert tracker.has_fresh_snapshot()
    assert totals[1]["online"] is True
    counter_insert = next(
        args for query, args in pool.connections[-1].executed
        if "INSERT INTO client_traffic_counters" in query
    )
    assert counter_insert[1].startswith(f"hysteria:{runtime_port}:")
    assert counter_insert[3:5] == (1234, 5678)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("traffic_delta", "expected_bucket", "fail_bucket"),
    [((100, 250), True, False), ((0, 0), False, False), ((100, 250), False, True)],
)
async def test_snapshot_persists_only_positive_traffic_delta_at_all_grains(
    monkeypatch, traffic_delta, expected_bucket, fail_bucket,
):
    import app.usage_tracker as usage_module
    from app._protocols.stats import StatsResult

    tracker = UsageTracker()
    runtime_id = "hysteria_alice_1"
    pool = _EmptyPool(
        client_rows=[{
            "id": 1, "name": "alice", "type": "hysteria", "config": "",
            "client_pubkey": None, "ip_address": None, "tg_id": None,
            "username": "", "sub_token": "",
        }],
        traffic_delta=traffic_delta,
        fail_bucket=fail_bucket,
    )
    monkeypatch.setattr(usage_module.db, "_pool", pool)
    hysteria = StatsResult({runtime_id: {
        "sources": {"hysteria:9999": {"rx_bytes": 1234, "tx_bytes": 5678}},
        "rx_bytes": 1234, "tx_bytes": 5678,
    }}, True)
    hysteria.available_ports = {9999}
    online = StatsResult({runtime_id: 1}, True)
    online.available_ports = {9999}
    for name, value in (
        ("get_live_stats", StatsResult({}, True)),
        ("get_hysteria_stats", hysteria),
        ("get_hysteria_online_clients", online),
        ("get_xray_stats", StatsResult({}, True)),
    ):
        monkeypatch.setattr(usage_module.protocols, name, AsyncMock(return_value=value))

    if fail_bucket:
        with pytest.raises(RuntimeError, match="bucket insert failed"):
            await tracker.snapshot()
        assert not any(
            "INSERT INTO client_traffic_counters" in query
            for query, _ in pool.connections[-1].executed
        )
        return

    await tracker.snapshot()

    counter_query = next(
        query for query, _ in pool.connections[-1].executed
        if "INSERT INTO client_traffic_counters" in query
    )
    assert "last_rx_delta = CASE" in counter_query
    assert "last_tx_delta = CASE" in counter_query
    assert "counter_epoch = EXCLUDED.counter_epoch" in counter_query
    history = [
        (query, args) for query, args in pool.connections[-1].executed
        if "INSERT INTO traffic_usage_buckets" in query
    ]
    assert bool(history) is expected_bucket
    if expected_bucket:
        history_query, history_args = history[0]
        assert "('minute', date_trunc('minute', NOW()))" in history_query
        assert "('hour', date_trunc('hour', NOW()))" in history_query
        assert "('day', date_trunc('day', NOW()))" in history_query
        assert history_args == (
            1,
            None,
            "hysteria:9999:" + hashlib.sha256(runtime_id.encode()).hexdigest()[:16],
            100,
            250,
        )


@pytest.mark.asyncio
async def test_telemetry_cleanup_uses_each_retention_window(monkeypatch):
    import app.usage_tracker as usage_module

    pool = _EmptyPool()
    monkeypatch.setattr(usage_module.db, "_pool", pool)

    await usage_module.cleanup_telemetry_history()

    queries = [query for query, _ in pool.connections[-1].executed]
    assert "INTERVAL '7 days'" in queries[0]
    assert "INTERVAL '90 days'" in queries[0]
    assert "INTERVAL '24 months'" in queries[0]
    assert "INTERVAL '30 days'" in queries[1]


@pytest.mark.asyncio
async def test_running_hysteria_source_with_one_failed_endpoint_is_not_fresh(monkeypatch):
    import app.usage_tracker as usage_module
    from app._protocols.stats import StatsResult

    tracker = UsageTracker()
    monkeypatch.setattr(usage_module.db, "_pool", _EmptyPool())
    traffic = StatsResult({}, False)
    traffic.available_ports = {9999}
    online = StatsResult({}, False)
    online.available_ports = set()
    for name, result in (
        ("get_live_stats", StatsResult({}, True)),
        ("get_hysteria_stats", traffic),
        ("get_hysteria_online_clients", online),
        ("get_xray_stats", StatsResult({}, True)),
    ):
        monkeypatch.setattr(usage_module.protocols, name, AsyncMock(return_value=result))

    await tracker.snapshot()

    assert tracker.last_snapshot_at is None
    assert not tracker.has_fresh_snapshot()


@pytest.mark.asyncio
async def test_snapshot_keeps_previous_sample_fresh_while_collection_is_pending(monkeypatch):
    import app.usage_tracker as usage_module
    from app._protocols.stats import StatsResult

    tracker = UsageTracker()
    now = [100.0]
    monkeypatch.setattr("app.usage_tracker.time.monotonic", lambda: now[0])
    monkeypatch.setattr(usage_module.db, "_pool", _EmptyPool())
    tracker._has_completed_snapshot = True
    tracker._last_snapshot_succeeded = True
    tracker._last_snapshot_monotonic = now[0]
    tracker._current = {1: {"online": True}}
    started = asyncio.Event()
    release = asyncio.Event()

    async def wait_for_sources(*_args):
        started.set()
        await release.wait()
        return StatsResult({}, True)

    for name in (
        "get_live_stats",
        "get_hysteria_stats",
        "get_hysteria_online_clients",
        "get_xray_stats",
    ):
        monkeypatch.setattr(usage_module.protocols, name, wait_for_sources)

    pending = asyncio.create_task(tracker.snapshot())
    await started.wait()
    assert tracker.has_fresh_snapshot()
    release.set()
    await pending
    assert tracker.has_fresh_snapshot()


@pytest.mark.asyncio
async def test_current_snapshot_returns_activity_and_metadata_together(monkeypatch):
    tracker = UsageTracker()
    sampled_at = datetime.now().astimezone()
    monkeypatch.setattr("app.usage_tracker.time.monotonic", lambda: 100.0)
    tracker._has_completed_snapshot = True
    tracker._current = {1: {"online": True}}
    tracker.last_snapshot_at = sampled_at
    tracker._last_snapshot_monotonic = 100.0
    tracker._last_snapshot_succeeded = True

    usage, available, timestamp = await tracker.current_snapshot()

    assert usage == {1: {"online": True}}
    assert available is True
    assert timestamp is sampled_at


def _live_stats(rx=63_218_647, tx=3_307_124_817, online=True, iface="awg2"):
    return {iface[:4] and "9GRr3nnc": {
        "interface": iface, "rx_bytes": rx, "tx_bytes": tx,
        "online": online, "last_handshake": "1 minute ago",
        "endpoint_ip": "198.51.100.31",  # live уже нормализует хост
    }}


def test_wireguard_client_ever_gets_awg_observation():
    client = {"id": 324, "type": "wireguard", "client_pubkey": "9GRr3nncysoz="}
    obs, states, ips = [], {}, set()
    _apply_awg_observation(client, _live_stats(), obs, states, ips)
    assert ("awg:awg2", 63_218_647, 3_307_124_817) in obs
    assert states[324]["online"] is True
    assert ips == {"198.51.100.31"}


def test_offline_peer_keeps_handshake_and_no_endpoint():
    client = {"id": 1, "type": "wireguard", "client_pubkey": "9GRr3nncxxx"}
    obs, states, ips = [], {}, set()
    _apply_awg_observation(client, _live_stats(online=False), obs, states, ips)
    assert obs and states[1] == {"online": False, "last_handshake": "1 minute ago"}
    assert ips == set()


def test_existing_hysteria_state_not_clobbered():
    client = {"id": 5, "type": "wireguard", "client_pubkey": "9GRr3nncxxx"}
    states = {5: {"online": True, "last_handshake": "active"}}
    _apply_awg_observation(client, _live_stats(), [], states, set())
    assert states[5] == {"online": True, "last_handshake": "active"}


def test_clients_without_pubkey_are_skipped():
    obs = []
    _apply_awg_observation({"id": 9, "type": "hysteria", "client_pubkey": None},
                           _live_stats(), obs, {}, set())
    assert obs == []


def test_ip_history_and_hysteria_ip_persistence_disabled():
    import asyncio
    from app.routers._shared.operations import _remember_hysteria_client_ip
    from app.usage_tracker import usage_tracker

    class FailDb:
        async def execute(self, *args, **kwargs):
            raise AssertionError("VPN client IP must not be persisted")

    assert asyncio.run(usage_tracker.ip_history(123)) == []
    asyncio.run(_remember_hysteria_client_ip(FailDb(), 123, "198.51.100.42:443"))
