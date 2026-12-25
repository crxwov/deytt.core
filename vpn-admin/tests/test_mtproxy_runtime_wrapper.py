import asyncio
from importlib.machinery import SourceFileLoader
import importlib.util
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

from app.config import Settings

WRAPPER_PATH = Path(__file__).resolve().parents[2] / "server-configs" / "mtproxy" / "deytt-mtproxy-run"


def _load_wrapper():
    loader = SourceFileLoader("deytt_mtproxy_run", str(WRAPPER_PATH))
    spec = importlib.util.spec_from_loader("deytt_mtproxy_run", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["deytt_mtproxy_run"] = mod
    loader.exec_module(mod)
    return mod


def test_mtproxy_default_max_conns_is_32():
    assert Settings(_env_file=None).mtproxy_default_max_conns == 32


def test_patch_module_sets_nodelay_pool_limit_and_ipv6_fallback(monkeypatch):
    wrapper = _load_wrapper()
    sock_calls = []

    class FakePool:
        MAX_CONNS_IN_POOL = 16

        def __init__(self):
            self.pools = {}

        def is_conn_dead(self, reader, writer):
            return writer.dead

    fake_pool = FakePool()

    def orig_keepalive(sock, interval=40, attempts=5):
        sock_calls.append(("keepalive", interval, attempts))

    def orig_setsockopt(sock, level, opt, val):
        sock_calls.append(("setsockopt", level, opt, val))

    fake_mod = SimpleNamespace(
        set_keepalive=orig_keepalive,
        try_setsockopt=orig_setsockopt,
        TgConnectionPool=FakePool,
        tg_connection_pool=fake_pool,
        my_ip_info={"ipv4": "1.2.3.4", "ipv6": None},
        init_ip_info=lambda: None,
        create_utilitary_tasks=lambda loop: [],
        print_err=lambda *args: None,
    )
    monkeypatch.setattr(wrapper, "_probe_local_ipv6", lambda: "2001:db8::1")

    wrapper.patch_module(fake_mod)

    assert FakePool.MAX_CONNS_IN_POOL == 4
    fake_mod.set_keepalive(object(), interval=25, attempts=3)
    assert ("keepalive", 25, 3) in sock_calls
    assert ("setsockopt", socket.IPPROTO_TCP, socket.TCP_NODELAY, 1) in sock_calls

    fake_mod.init_ip_info()
    assert fake_mod.my_ip_info["ipv6"] == "2001:db8::1"


def test_sweep_pool_once_aborts_dead_and_removes_cancelled():
    wrapper = _load_wrapper()

    class FakeTransport:
        def __init__(self):
            self.aborted = False

        def abort(self):
            self.aborted = True

    class FakeWriter:
        def __init__(self, dead):
            self.dead = dead
            self.transport = FakeTransport()

    class FakePool:
        def __init__(self):
            self.pools = {}

        def is_conn_dead(self, reader, writer):
            return writer.dead

    async def scenario():
        loop = asyncio.get_running_loop()
        dead_writer = FakeWriter(True)
        live_writer = FakeWriter(False)
        dead_fut = loop.create_future()
        dead_fut.set_result((None, dead_writer))
        live_fut = loop.create_future()
        live_fut.set_result((None, live_writer))
        cancelled_fut = loop.create_future()
        cancelled_fut.cancel()

        pool = FakePool()
        pool.pools[("2001:67c:04e8:f002::a", 443, None)] = [dead_fut, live_fut, cancelled_fut]
        closed = wrapper._sweep_pool_once(pool)
        assert closed == 1
        assert dead_writer.transport.aborted is True
        assert live_writer.transport.aborted is False
        assert pool.pools[("2001:67c:04e8:f002::a", 443, None)] == [live_fut]

    asyncio.run(scenario())
